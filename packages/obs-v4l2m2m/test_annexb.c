/*
 * Unit tests for obs-v4l2m2m Annex-B parameter-set extraction.
 * SPDX-License-Identifier: GPL-2.0-or-later
 */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "annexb.h"
#include "params.h"

struct collect_buf {
	uint8_t data[128];
	size_t used;
};

static void collect_nalu(const uint8_t *nalu, size_t len, void *ctx)
{
	struct collect_buf *buf = ctx;

	assert(buf->used + len <= sizeof(buf->data));
	memcpy(buf->data + buf->used, nalu, len);
	buf->used += len;
}

static size_t run_extract(bool is_hevc, const uint8_t *in, size_t in_len,
			  uint8_t *out)
{
	struct collect_buf buf = { 0 };

	obs_v4l2m2m_extract_annexb_headers(is_hevc, in, in_len, collect_nalu,
					   &buf);
	if (out && buf.used)
		memcpy(out, buf.data, buf.used);
	return buf.used;
}

int main(void)
{
	uint8_t out[128];
	size_t n;

	/* H.264: 4-byte SPS (0x67), 3-byte PPS (0x68), 4-byte IDR (0x65) */
	const uint8_t h264[] = {
		0x00, 0x00, 0x00, 0x01, 0x67, 0x64, 0x00, 0x28,
		0x00, 0x00, 0x01, 0x68, 0xee, 0x3c,
		0x00, 0x00, 0x00, 0x01, 0x65, 0x88, 0x84, 0x01,
	};
	n = run_extract(false, h264, sizeof(h264), out);
	assert(n == 14);
	assert(memcmp(out, h264, 14) == 0);

	/* HEVC: VPS (32 -> 0x40), SPS (33 -> 0x42), PPS (34 -> 0x44), IDR (19 -> 0x26) */
	const uint8_t hevc[] = {
		0x00, 0x00, 0x00, 0x01, 0x40, 0x01, 0x0c,
		0x00, 0x00, 0x00, 0x01, 0x42, 0x01, 0x01,
		0x00, 0x00, 0x00, 0x01, 0x44, 0x01, 0xc0,
		0x00, 0x00, 0x00, 0x01, 0x26, 0x01, 0xaf,
	};
	n = run_extract(true, hevc, sizeof(hevc), out);
	assert(n == 21);
	assert(memcmp(out, hevc, 21) == 0);

	/* Leading non-start-code garbage followed by SPS */
	const uint8_t prefixed[] = {
		0xff, 0xaa, 0x00, 0x00, 0x01, 0x67, 0x42, 0xe0,
	};
	n = run_extract(false, prefixed, sizeof(prefixed), out);
	assert(n == 6);
	assert(memcmp(out, prefixed + 2, 6) == 0);

	/* No headers -> 0 bytes */
	const uint8_t slice[] = { 0x00, 0x00, 0x00, 0x01, 0x41, 0x9a, 0x00 };
	assert(run_extract(false, slice, sizeof(slice), out) == 0);

	/* Truncated / empty / 1-byte HEVC header -> 0 bytes, no OOB */
	const uint8_t trunc_hevc[] = { 0x00, 0x00, 0x00, 0x01, 0x40 };
	assert(run_extract(true, trunc_hevc, sizeof(trunc_hevc), out) == 0);
	assert(run_extract(false, NULL, 0, out) == 0);
	assert(run_extract(false, slice, 3, out) == 0);

	/* Parameter bounds: out-of-range 64-bit bitrates & keyint must clamp without UB */
	assert(obs_v4l2m2m_clamp_bitrate_kbps(INT64_MIN) ==
	       V4L2M2M_BITRATE_DEFAULT_KBPS);
	assert(obs_v4l2m2m_clamp_bitrate_kbps(-1) ==
	       V4L2M2M_BITRATE_DEFAULT_KBPS);
	assert(obs_v4l2m2m_clamp_bitrate_kbps(0) ==
	       V4L2M2M_BITRATE_DEFAULT_KBPS);
	assert(obs_v4l2m2m_clamp_bitrate_kbps(99) ==
	       V4L2M2M_BITRATE_DEFAULT_KBPS);
	assert(obs_v4l2m2m_clamp_bitrate_kbps(100) == 100);
	assert(obs_v4l2m2m_clamp_bitrate_kbps(6000) == 6000);
	assert(obs_v4l2m2m_clamp_bitrate_kbps(200000) == 200000);
	assert(obs_v4l2m2m_clamp_bitrate_kbps(200001) ==
	       V4L2M2M_BITRATE_MAX_KBPS);
	assert(obs_v4l2m2m_clamp_bitrate_kbps(INT64_MAX) ==
	       V4L2M2M_BITRATE_MAX_KBPS);
	assert(obs_v4l2m2m_bitrate_bps(INT64_MAX) == 200000000LL);
	assert(obs_v4l2m2m_rc_max_rate_bps(INT64_MAX) == 400000000LL);
	assert(obs_v4l2m2m_bitrate_bps(INT64_MIN) == 6000000LL);
	assert(obs_v4l2m2m_rc_max_rate_bps(INT64_MIN) == 12000000LL);

	assert(obs_v4l2m2m_compute_gop_size(0, 30, 1) == 60);
	assert(obs_v4l2m2m_compute_gop_size(-5, 60, 1) == 120);
	assert(obs_v4l2m2m_compute_gop_size(INT64_MIN, 30, 1) == 60);
	assert(obs_v4l2m2m_compute_gop_size(5, 30, 1) == 150);
	assert(obs_v4l2m2m_compute_gop_size(INT64_MAX, 60, 1) == 1200);
	assert(obs_v4l2m2m_compute_gop_size(INT64_MAX, (uint32_t)INT_MAX, 1) ==
	       INT_MAX);
	assert(obs_v4l2m2m_compute_gop_size(1, 1, 100) == 1);
	assert(obs_v4l2m2m_compute_gop_size(2, 30, 0) == 1);

	printf("test_annexb: PASS\n");
	return 0;
}
