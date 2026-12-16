# obs-v4l2m2m

OBS Studio encoder plugin that exposes hardware H.264 (`v4l2m2m_h264`) and
HEVC (`v4l2m2m_hevc`) video encoders backed by Linux V4L2 stateful
memory-to-memory devices through FFmpeg (`h264_v4l2m2m` / `hevc_v4l2m2m`).

At startup the plugin probes `/dev/video*` using standard V4L2 capability and
format enumeration (`VIDIOC_QUERYCAP`, `VIDIOC_ENUM_FMT`) and registers each
encoder only when both a matching V4L2 M2M device (NV12 input, H.264/HEVC
output) and the FFmpeg codec are present. It takes native NV12 frames from OBS
and extracts Annex-B parameter-set NALUs (SPS/PPS for H.264; VPS/SPS/PPS for
HEVC) from the first keyframe for OBS muxers.
