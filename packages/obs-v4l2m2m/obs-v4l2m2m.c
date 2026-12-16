/*
 * obs-v4l2m2m: Hardware H.264 and HEVC video encoders for OBS Studio using
 * Linux V4L2 stateful memory-to-memory devices via FFmpeg (h264_v4l2m2m /
 * hevc_v4l2m2m).
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <linux/videodev2.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

#include <libavcodec/avcodec.h>
#include <libavutil/frame.h>
#include <libavutil/imgutils.h>
#include <libavutil/opt.h>

#include <obs/obs-module.h>
#include <obs/obs-nal.h>
#include <obs/util/darray.h>

#include "annexb.h"
#include "params.h"

OBS_DECLARE_MODULE()

MODULE_EXPORT const char *obs_module_name(void)
{
	return "V4L2 M2M Hardware Encoders";
}

MODULE_EXPORT const char *obs_module_description(void)
{
	return "Hardware-accelerated H.264 and HEVC video encoding via Linux V4L2 M2M";
}

#define v4l2_log(level, enc, fmt, ...)                                      \
	blog(level, "[v4l2m2m: '%s'] " fmt,                                 \
	     (enc) ? obs_encoder_get_name((enc)->encoder) : "probe",        \
	     ##__VA_ARGS__)

static bool v4l2_enum_has_pixfmt(int fd, enum v4l2_buf_type type,
				 uint32_t fourcc)
{
	struct v4l2_fmtdesc desc;

	memset(&desc, 0, sizeof(desc));
	desc.type = type;
	for (desc.index = 0; ioctl(fd, VIDIOC_ENUM_FMT, &desc) == 0;
	     desc.index++) {
		if (desc.pixelformat == fourcc)
			return true;
	}
	return false;
}

static bool v4l2_enum_has_raw_nv12(int fd, enum v4l2_buf_type type)
{
	return v4l2_enum_has_pixfmt(fd, type, V4L2_PIX_FMT_NV12) ||
	       v4l2_enum_has_pixfmt(fd, type, V4L2_PIX_FMT_NV12M);
}

static bool v4l2_hw_encoder_available(uint32_t coded_fourcc,
				      const char *avcodec_name)
{
	if (!avcodec_find_encoder_by_name(avcodec_name))
		return false;

	for (int i = 0; i < 64; i++) {
		char path[32];
		struct v4l2_capability cap;
		uint32_t caps;
		enum v4l2_buf_type cap_type, out_type;
		int fd;

		snprintf(path, sizeof(path), "/dev/video%d", i);
		fd = open(path, O_RDWR | O_NONBLOCK);
		if (fd < 0)
			continue;

		memset(&cap, 0, sizeof(cap));
		if (ioctl(fd, VIDIOC_QUERYCAP, &cap) < 0) {
			close(fd);
			continue;
		}
		caps = (cap.capabilities & V4L2_CAP_DEVICE_CAPS)
			       ? cap.device_caps
			       : cap.capabilities;

		if (caps & V4L2_CAP_VIDEO_M2M_MPLANE) {
			cap_type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
			out_type = V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE;
		} else if (caps & V4L2_CAP_VIDEO_M2M) {
			cap_type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
			out_type = V4L2_BUF_TYPE_VIDEO_OUTPUT;
		} else {
			close(fd);
			continue;
		}

		bool ok = v4l2_enum_has_pixfmt(fd, cap_type, coded_fourcc) &&
			  v4l2_enum_has_raw_nv12(fd, out_type);
		close(fd);
		if (ok) {
			blog(LOG_INFO,
			     "[v4l2m2m] detected %s hardware encoder on %s",
			     avcodec_name, path);
			return true;
		}
	}
	return false;
}

struct v4l2m2m_encoder {
	obs_encoder_t *encoder;
	bool is_hevc;
	const char *codec_name;

	AVCodecContext *ctx;
	AVFrame *frame;
	AVPacket *pkt;

	uint32_t width;
	uint32_t height;
	bool got_first_packet;
	DARRAY(uint8_t) extra_data;
	DARRAY(uint8_t) pkt_buf;
};

static void append_extra_data(const uint8_t *nalu, size_t len, void *ctx)
{
	struct v4l2m2m_encoder *enc = ctx;

	da_push_back_array(enc->extra_data, nalu, len);
}

static void extract_annexb_headers(struct v4l2m2m_encoder *enc,
				   const uint8_t *data, size_t size)
{
	da_resize(enc->extra_data, 0);
	obs_v4l2m2m_extract_annexb_headers(enc->is_hevc, data, size,
					   append_extra_data, enc);
}

static void v4l2m2m_set_colorimetry(AVCodecContext *ctx,
				    const struct video_output_info *voi)
{
	ctx->color_range = (voi->range == VIDEO_RANGE_FULL) ? AVCOL_RANGE_JPEG
							    : AVCOL_RANGE_MPEG;

	switch (voi->colorspace) {
	case VIDEO_CS_601:
		ctx->color_primaries = AVCOL_PRI_SMPTE170M;
		ctx->color_trc = AVCOL_TRC_SMPTE170M;
		ctx->colorspace = AVCOL_SPC_SMPTE170M;
		break;
	case VIDEO_CS_2100_PQ:
		ctx->color_primaries = AVCOL_PRI_BT2020;
		ctx->color_trc = AVCOL_TRC_SMPTE2084;
		ctx->colorspace = AVCOL_SPC_BT2020_NCL;
		break;
	case VIDEO_CS_2100_HLG:
		ctx->color_primaries = AVCOL_PRI_BT2020;
		ctx->color_trc = AVCOL_TRC_ARIB_STD_B67;
		ctx->colorspace = AVCOL_SPC_BT2020_NCL;
		break;
	case VIDEO_CS_709:
	default:
		ctx->color_primaries = AVCOL_PRI_BT709;
		ctx->color_trc = AVCOL_TRC_BT709;
		ctx->colorspace = AVCOL_SPC_BT709;
		break;
	}
}

static void v4l2m2m_destroy(void *data)
{
	struct v4l2m2m_encoder *enc = data;

	if (!enc)
		return;
	if (enc->pkt)
		av_packet_free(&enc->pkt);
	if (enc->frame)
		av_frame_free(&enc->frame);
	if (enc->ctx)
		avcodec_free_context(&enc->ctx);
	da_free(enc->extra_data);
	da_free(enc->pkt_buf);
	bfree(enc);
}

static void *v4l2m2m_create_common(obs_data_t *settings, obs_encoder_t *encoder,
				   bool is_hevc)
{
	const char *codec_name = is_hevc ? "hevc_v4l2m2m" : "h264_v4l2m2m";
	const AVCodec *codec = avcodec_find_encoder_by_name(codec_name);
	if (!codec) {
		blog(LOG_ERROR, "[v4l2m2m] FFmpeg encoder '%s' not found",
		     codec_name);
		return NULL;
	}

	video_t *video = obs_encoder_video(encoder);
	const struct video_output_info *voi = video_output_get_info(video);
	if (!voi || voi->fps_num == 0 || voi->fps_den == 0 ||
	    voi->fps_num > (uint32_t)INT_MAX || voi->fps_den > (uint32_t)INT_MAX)
		return NULL;

	uint32_t width = obs_encoder_get_width(encoder);
	uint32_t height = obs_encoder_get_height(encoder);
	if (width < 16 || height < 16 || width > (uint32_t)INT_MAX ||
	    height > (uint32_t)INT_MAX || (width & 1) || (height & 1)) {
		blog(LOG_ERROR,
		     "[v4l2m2m] unsupported NV12 dimensions %ux%u",
		     width, height);
		return NULL;
	}

	struct v4l2m2m_encoder *enc = bzalloc(sizeof(*enc));
	enc->encoder = encoder;
	enc->is_hevc = is_hevc;
	enc->codec_name = codec_name;
	enc->width = width;
	enc->height = height;

	enc->ctx = avcodec_alloc_context3(codec);
	enc->frame = av_frame_alloc();
	enc->pkt = av_packet_alloc();
	if (!enc->ctx || !enc->frame || !enc->pkt)
		goto fail;

	int64_t bitrate_kbps = obs_v4l2m2m_clamp_bitrate_kbps(
		obs_data_get_int(settings, "bitrate"));
	int64_t keyint_sec = obs_data_get_int(settings, "keyint_sec");
	const char *profile = obs_data_get_string(settings, "profile");

	enc->ctx->width = (int)enc->width;
	enc->ctx->height = (int)enc->height;
	enc->ctx->pix_fmt = AV_PIX_FMT_NV12;
	enc->ctx->time_base = (AVRational){ (int)voi->fps_den,
					    (int)voi->fps_num };
	enc->ctx->framerate = (AVRational){ (int)voi->fps_num,
					    (int)voi->fps_den };
	enc->ctx->bit_rate = obs_v4l2m2m_bitrate_bps(bitrate_kbps);
	enc->ctx->rc_max_rate = obs_v4l2m2m_rc_max_rate_bps(bitrate_kbps);
	enc->ctx->max_b_frames = 0;
	enc->ctx->gop_size = obs_v4l2m2m_compute_gop_size(
		keyint_sec, voi->fps_num, voi->fps_den);

	if (!is_hevc && profile && *profile) {
		if (strcmp(profile, "baseline") == 0)
			enc->ctx->profile = AV_PROFILE_H264_BASELINE;
		else if (strcmp(profile, "main") == 0)
			enc->ctx->profile = AV_PROFILE_H264_MAIN;
		else if (strcmp(profile, "high") == 0)
			enc->ctx->profile = AV_PROFILE_H264_HIGH;
	} else if (is_hevc) {
		enc->ctx->profile = AV_PROFILE_HEVC_MAIN;
	}

	v4l2m2m_set_colorimetry(enc->ctx, voi);

	int ret = avcodec_open2(enc->ctx, codec, NULL);
	if (ret < 0) {
		char errbuf[AV_ERROR_MAX_STRING_SIZE];
		av_strerror(ret, errbuf, sizeof(errbuf));
		v4l2_log(LOG_ERROR, enc, "avcodec_open2(%s) failed: %s",
			 codec_name, errbuf);
		goto fail;
	}

	enc->frame->format = enc->ctx->pix_fmt;
	enc->frame->width = enc->ctx->width;
	enc->frame->height = enc->ctx->height;
	if (av_frame_get_buffer(enc->frame, 32) < 0)
		goto fail;

	v4l2_log(LOG_INFO, enc,
		 "initialized %s (%ux%u @ %u/%u fps, %lld kbps, gop=%d)",
		 codec_name, enc->width, enc->height, voi->fps_num,
		 voi->fps_den, (long long)bitrate_kbps, enc->ctx->gop_size);
	return enc;

fail:
	v4l2m2m_destroy(enc);
	return NULL;
}

static void *v4l2m2m_h264_create(obs_data_t *settings, obs_encoder_t *encoder)
{
	return v4l2m2m_create_common(settings, encoder, false);
}

static void *v4l2m2m_hevc_create(obs_data_t *settings, obs_encoder_t *encoder)
{
	return v4l2m2m_create_common(settings, encoder, true);
}

static bool v4l2m2m_encode(void *data, struct encoder_frame *frame,
			   struct encoder_packet *packet,
			   bool *received_packet)
{
	struct v4l2m2m_encoder *enc = data;
	int ret;

	*received_packet = false;

	if (!frame->data[0] || !frame->data[1] ||
	    frame->linesize[0] < enc->width ||
	    frame->linesize[1] < enc->width) {
		v4l2_log(LOG_ERROR, enc, "invalid NV12 input frame");
		return false;
	}

	if (av_frame_make_writable(enc->frame) < 0)
		return false;
	if (enc->frame->linesize[0] < (int)enc->width ||
	    enc->frame->linesize[1] < (int)enc->width) {
		v4l2_log(LOG_ERROR, enc, "invalid destination NV12 stride");
		return false;
	}

	/* Copy NV12 Y plane and interleaved UV plane respecting strides */
	for (uint32_t y = 0; y < enc->height; y++) {
		memcpy(enc->frame->data[0] +
			       (size_t)y * (size_t)enc->frame->linesize[0],
		       frame->data[0] + (size_t)y * (size_t)frame->linesize[0],
		       enc->width);
	}
	uint32_t uv_h = enc->height / 2;
	for (uint32_t y = 0; y < uv_h; y++) {
		memcpy(enc->frame->data[1] +
			       (size_t)y * (size_t)enc->frame->linesize[1],
		       frame->data[1] + (size_t)y * (size_t)frame->linesize[1],
		       enc->width);
	}

	enc->frame->pts = frame->pts;
	enc->frame->pict_type = AV_PICTURE_TYPE_NONE;

	ret = avcodec_send_frame(enc->ctx, enc->frame);
	if (ret == AVERROR(EAGAIN)) {
		/*
		 * Output queue full: drain one packet first, then retry sending
		 * this frame so no input frame is dropped.
		 */
		av_packet_unref(enc->pkt);
		ret = avcodec_receive_packet(enc->ctx, enc->pkt);
		if (ret < 0) {
			char errbuf[AV_ERROR_MAX_STRING_SIZE];
			av_strerror(ret, errbuf, sizeof(errbuf));
			v4l2_log(LOG_ERROR, enc,
				 "avcodec_receive_packet (after EAGAIN) failed: %s",
				 errbuf);
			return false;
		}
		int sret = avcodec_send_frame(enc->ctx, enc->frame);
		if (sret < 0) {
			char errbuf[AV_ERROR_MAX_STRING_SIZE];
			av_strerror(sret, errbuf, sizeof(errbuf));
			v4l2_log(LOG_ERROR, enc,
				 "avcodec_send_frame retry failed: %s", errbuf);
			return false;
		}
		goto have_packet;
	}
	if (ret < 0) {
		char errbuf[AV_ERROR_MAX_STRING_SIZE];
		av_strerror(ret, errbuf, sizeof(errbuf));
		v4l2_log(LOG_ERROR, enc, "avcodec_send_frame failed: %s",
			 errbuf);
		return false;
	}

	av_packet_unref(enc->pkt);
	ret = avcodec_receive_packet(enc->ctx, enc->pkt);
	if (ret == AVERROR(EAGAIN) || ret == AVERROR_EOF)
		return true;
	if (ret < 0) {
		char errbuf[AV_ERROR_MAX_STRING_SIZE];
		av_strerror(ret, errbuf, sizeof(errbuf));
		v4l2_log(LOG_ERROR, enc, "avcodec_receive_packet failed: %s",
			 errbuf);
		return false;
	}

have_packet:
	if (!enc->got_first_packet && enc->pkt->size > 0) {
		extract_annexb_headers(enc, enc->pkt->data,
				       (size_t)enc->pkt->size);
		enc->got_first_packet = true;
	}

	da_copy_array(enc->pkt_buf, enc->pkt->data, (size_t)enc->pkt->size);

	packet->data = enc->pkt_buf.array;
	packet->size = enc->pkt_buf.num;
	packet->type = OBS_ENCODER_VIDEO;
	packet->pts = enc->pkt->pts;
	packet->dts = (enc->pkt->dts != AV_NOPTS_VALUE) ? enc->pkt->dts
							: enc->pkt->pts;
	packet->keyframe = (enc->pkt->flags & AV_PKT_FLAG_KEY) != 0;
	packet->priority = packet->keyframe ? OBS_NAL_PRIORITY_HIGHEST
					    : OBS_NAL_PRIORITY_HIGH;
	*received_packet = true;
	return true;
}

static void v4l2m2m_video_info(void *data, struct video_scale_info *info)
{
	UNUSED_PARAMETER(data);
	info->format = VIDEO_FORMAT_NV12;
}

static bool v4l2m2m_extra_data(void *data, uint8_t **extra_data, size_t *size)
{
	struct v4l2m2m_encoder *enc = data;

	if (!enc->extra_data.num)
		return false;
	*extra_data = enc->extra_data.array;
	*size = enc->extra_data.num;
	return true;
}

static void v4l2m2m_h264_defaults(obs_data_t *settings)
{
	obs_data_set_default_int(settings, "bitrate",
				 V4L2M2M_BITRATE_DEFAULT_KBPS);
	obs_data_set_default_int(settings, "keyint_sec",
				 V4L2M2M_KEYINT_DEFAULT_SEC);
	obs_data_set_default_string(settings, "profile", "high");
}

static void v4l2m2m_hevc_defaults(obs_data_t *settings)
{
	obs_data_set_default_int(settings, "bitrate",
				 V4L2M2M_BITRATE_DEFAULT_KBPS);
	obs_data_set_default_int(settings, "keyint_sec",
				 V4L2M2M_KEYINT_DEFAULT_SEC);
	obs_data_set_default_string(settings, "profile", "main");
}

static obs_properties_t *v4l2m2m_properties_common(bool is_hevc)
{
	obs_properties_t *props = obs_properties_create();
	obs_property_t *p;

	p = obs_properties_add_int(props, "bitrate", "Bitrate",
				   V4L2M2M_BITRATE_MIN_KBPS,
				   V4L2M2M_BITRATE_MAX_KBPS, 50);
	obs_property_int_set_suffix(p, " Kbps");

	p = obs_properties_add_int(props, "keyint_sec", "Keyframe Interval", 0,
				   V4L2M2M_KEYINT_MAX_SEC, 1);
	obs_property_int_set_suffix(p, " s");

	if (!is_hevc) {
		p = obs_properties_add_list(props, "profile", "Profile",
					    OBS_COMBO_TYPE_LIST,
					    OBS_COMBO_FORMAT_STRING);
		obs_property_list_add_string(p, "high", "high");
		obs_property_list_add_string(p, "main", "main");
		obs_property_list_add_string(p, "baseline", "baseline");
	}

	return props;
}

static obs_properties_t *v4l2m2m_h264_properties(void *unused)
{
	UNUSED_PARAMETER(unused);
	return v4l2m2m_properties_common(false);
}

static obs_properties_t *v4l2m2m_hevc_properties(void *unused)
{
	UNUSED_PARAMETER(unused);
	return v4l2m2m_properties_common(true);
}

static const char *v4l2m2m_h264_getname(void *unused)
{
	UNUSED_PARAMETER(unused);
	return "V4L2 M2M H.264 (Hardware)";
}

static const char *v4l2m2m_hevc_getname(void *unused)
{
	UNUSED_PARAMETER(unused);
	return "V4L2 M2M HEVC (Hardware)";
}

static struct obs_encoder_info v4l2m2m_h264_info = {
	.id = "v4l2m2m_h264",
	.type = OBS_ENCODER_VIDEO,
	.codec = "h264",
	.get_name = v4l2m2m_h264_getname,
	.create = v4l2m2m_h264_create,
	.destroy = v4l2m2m_destroy,
	.encode = v4l2m2m_encode,
	.get_defaults = v4l2m2m_h264_defaults,
	.get_properties = v4l2m2m_h264_properties,
	.get_extra_data = v4l2m2m_extra_data,
	.get_video_info = v4l2m2m_video_info,
};

static struct obs_encoder_info v4l2m2m_hevc_info = {
	.id = "v4l2m2m_hevc",
	.type = OBS_ENCODER_VIDEO,
	.codec = "hevc",
	.get_name = v4l2m2m_hevc_getname,
	.create = v4l2m2m_hevc_create,
	.destroy = v4l2m2m_destroy,
	.encode = v4l2m2m_encode,
	.get_defaults = v4l2m2m_hevc_defaults,
	.get_properties = v4l2m2m_hevc_properties,
	.get_extra_data = v4l2m2m_extra_data,
	.get_video_info = v4l2m2m_video_info,
};

bool obs_module_load(void)
{
	bool any = false;

	if (v4l2_hw_encoder_available(V4L2_PIX_FMT_H264, "h264_v4l2m2m")) {
		obs_register_encoder(&v4l2m2m_h264_info);
		any = true;
	}
	if (v4l2_hw_encoder_available(V4L2_PIX_FMT_HEVC, "hevc_v4l2m2m")) {
		obs_register_encoder(&v4l2m2m_hevc_info);
		any = true;
	}
	if (!any)
		blog(LOG_INFO,
		     "[v4l2m2m] no V4L2 M2M hardware encoders detected");
	return true;
}
