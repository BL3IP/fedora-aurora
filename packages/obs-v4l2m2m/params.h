/*
 * obs-v4l2m2m encoder parameter bounds and rate/GOP helpers.
 * SPDX-License-Identifier: GPL-2.0-or-later
 */
#ifndef OBS_V4L2M2M_PARAMS_H
#define OBS_V4L2M2M_PARAMS_H

#include <limits.h>
#include <stdint.h>

#define V4L2M2M_BITRATE_MIN_KBPS     100
#define V4L2M2M_BITRATE_DEFAULT_KBPS 6000
#define V4L2M2M_BITRATE_MAX_KBPS     200000

#define V4L2M2M_KEYINT_DEFAULT_SEC   2
#define V4L2M2M_KEYINT_MAX_SEC       20

static inline int64_t obs_v4l2m2m_clamp_bitrate_kbps(int64_t bitrate_kbps)
{
	if (bitrate_kbps < V4L2M2M_BITRATE_MIN_KBPS)
		return V4L2M2M_BITRATE_DEFAULT_KBPS;
	if (bitrate_kbps > V4L2M2M_BITRATE_MAX_KBPS)
		return V4L2M2M_BITRATE_MAX_KBPS;
	return bitrate_kbps;
}

static inline int64_t obs_v4l2m2m_bitrate_bps(int64_t bitrate_kbps)
{
	return obs_v4l2m2m_clamp_bitrate_kbps(bitrate_kbps) * 1000LL;
}

static inline int64_t obs_v4l2m2m_rc_max_rate_bps(int64_t bitrate_kbps)
{
	return obs_v4l2m2m_bitrate_bps(bitrate_kbps) * 2LL;
}

static inline int obs_v4l2m2m_compute_gop_size(int64_t keyint_sec,
					       uint32_t fps_num,
					       uint32_t fps_den)
{
	int64_t secs;
	uint64_t gop;

	if (fps_num == 0 || fps_den == 0)
		return 1;
	if (keyint_sec <= 0)
		secs = V4L2M2M_KEYINT_DEFAULT_SEC;
	else if (keyint_sec > V4L2M2M_KEYINT_MAX_SEC)
		secs = V4L2M2M_KEYINT_MAX_SEC;
	else
		secs = keyint_sec;

	gop = ((uint64_t)secs * (uint64_t)fps_num) / (uint64_t)fps_den;
	if (gop < 1)
		return 1;
	if (gop > (uint64_t)INT_MAX)
		return INT_MAX;
	return (int)gop;
}

#endif /* OBS_V4L2M2M_PARAMS_H */
