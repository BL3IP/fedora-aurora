/*
 * Annex-B parameter-set NALU extraction for obs-v4l2m2m.
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */
#ifndef OBS_V4L2M2M_ANNEXB_H
#define OBS_V4L2M2M_ANNEXB_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef void (*obs_v4l2m2m_nalu_cb)(const uint8_t *nalu, size_t len, void *ctx);

/*
 * Scan an Annex-B bitstream and invoke emit() for each parameter-set NALU
 * (H.264 SPS=7, PPS=8; HEVC VPS=32, SPS=33, PPS=34), preserving each NALU's
 * original start code.
 */
static inline void obs_v4l2m2m_extract_annexb_headers(bool is_hevc,
						      const uint8_t *data,
						      size_t size,
						      obs_v4l2m2m_nalu_cb emit,
						      void *ctx)
{
	size_t i = 0;

	if (!data || !emit || size < 4)
		return;

	while (i + 4 <= size) {
		size_t sc_len = 0;

		if (data[i] == 0 && data[i + 1] == 0) {
			if (data[i + 2] == 1)
				sc_len = 3;
			else if (i + 3 < size && data[i + 2] == 0 &&
				 data[i + 3] == 1)
				sc_len = 4;
		}
		if (!sc_len) {
			i++;
			continue;
		}

		size_t nalu_start = i + sc_len;
		size_t hdr_bytes = is_hevc ? 2 : 1;
		if (nalu_start + hdr_bytes > size)
			break;

		/* Find start of next NALU */
		size_t next = nalu_start;
		while (next + 3 <= size) {
			if (data[next] == 0 && data[next + 1] == 0 &&
			    (data[next + 2] == 1 ||
			     (next + 3 < size && data[next + 2] == 0 &&
			      data[next + 3] == 1)))
				break;
			next++;
		}
		if (next + 3 > size)
			next = size;

		bool is_hdr = false;
		if (is_hevc) {
			uint8_t nalu_type = (data[nalu_start] >> 1) & 0x3f;
			is_hdr = (nalu_type == 32 || nalu_type == 33 ||
				  nalu_type == 34);
		} else {
			uint8_t nalu_type = data[nalu_start] & 0x1f;
			is_hdr = (nalu_type == 7 || nalu_type == 8);
		}

		if (is_hdr)
			emit(data + i, next - i, ctx);

		i = next;
	}
}

#endif /* OBS_V4L2M2M_ANNEXB_H */
