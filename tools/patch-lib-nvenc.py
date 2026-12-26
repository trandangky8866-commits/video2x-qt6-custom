#!/usr/bin/env python3
"""Patch pinned libvideo2x (996b0bfa) encoder.cpp for NVENC-first H.264.

GUI stores only AVCodecID, so libx264 vs h264_nvenc cannot be chosen there.
This patch: probe-open h264_nvenc at the real task size; on success use it
(fixed-function block, frees CPU for decode/RIFE pre-post on Quadro P620),
on any failure fall back to libx264 exactly as before. x264 extra_opts are
translated for NVENC (crf=N -> rc=vbr,cq=N; x264 preset names -> p4) so the
GUI defaults crf=18/preset=ultrafast keep their meaning instead of failing
av_opt_set and leaving NVENC at its ~2 Mbps default.
Run after submodule checkout, before building libvideo2x:
    python tools/patch-lib-nvenc.py third_party/video2x/src/encoder.cpp
"""
import pathlib
import sys

path = pathlib.Path(sys.argv[1] if len(sys.argv) > 1
                    else "third_party/video2x/src/encoder.cpp")
src = path.read_text(encoding="utf-8")

# --- Anchor 1: encoder selection with a real probe-open -------------------
old1 = "    const AVCodec *encoder = avcodec_find_encoder(enc_cfg.codec);"
new1 = """    const AVCodec *encoder = nullptr;
    bool using_nvenc = false;
    if (enc_cfg.codec == AV_CODEC_ID_H264) {
        const AVCodec *nvenc = avcodec_find_encoder_by_name("h264_nvenc");
        if (nvenc != nullptr) {
            AVCodecContext *probe = avcodec_alloc_context3(nvenc);
            if (probe != nullptr) {
                probe->width = width;
                probe->height = height;
                probe->pix_fmt = AV_PIX_FMT_YUV420P;
                probe->time_base = {1, 30};
                probe->framerate = {30, 1};
                av_opt_set(probe->priv_data, "preset", "p4", 0);
                av_opt_set(probe->priv_data, "rc", "vbr", 0);
                av_opt_set(probe->priv_data, "cq", "18", 0);
                if (avcodec_open2(probe, nvenc, nullptr) == 0) {
                    encoder = nvenc;
                    using_nvenc = true;
                    logger()->info("Using h264_nvenc hardware encoder");
                } else {
                    logger()->warn(
                        "h264_nvenc unavailable, falling back to libx264"
                    );
                }
                avcodec_free_context(&probe);
            }
        }
        if (encoder == nullptr) {
            encoder = avcodec_find_encoder_by_name("libx264");
        }
    }
    if (encoder == nullptr) {
        encoder = avcodec_find_encoder(enc_cfg.codec);
    }"""
assert src.count(old1) == 1, f"anchor1 count={src.count(old1)}"
src = src.replace(old1, new1)

# --- Anchor 2: translate x264 extra_opts when NVENC is active -------------
old2 = """    // Set extra AVOptions
    for (const auto &[opt_name, opt_value] : enc_cfg.extra_opts) {
        std::string opt_name_str = fsutils::wstring_to_u8string(opt_name);
        std::string opt_value_str = fsutils::wstring_to_u8string(opt_value);"""
new2 = """    // Set extra AVOptions
    if (using_nvenc) {
        av_opt_set(enc_ctx_->priv_data, "preset", "p4", 0);
        av_opt_set(enc_ctx_->priv_data, "profile", "high", 0);
        if (enc_cfg.bit_rate == 0) {
            av_opt_set(enc_ctx_->priv_data, "rc", "vbr", 0);
            av_opt_set(enc_ctx_->priv_data, "cq", "18", 0);
        }
    }
    for (const auto &[opt_name, opt_value] : enc_cfg.extra_opts) {
        std::string opt_name_str = fsutils::wstring_to_u8string(opt_name);
        std::string opt_value_str = fsutils::wstring_to_u8string(opt_value);
        if (using_nvenc) {
            if (opt_name_str == "crf") {
                opt_name_str = "cq";
                if (enc_cfg.bit_rate == 0) {
                    av_opt_set(enc_ctx_->priv_data, "rc", "vbr", 0);
                }
            } else if (
                opt_name_str == "preset" && !opt_value_str.empty()
                && opt_value_str[0] != 'p'
            ) {
                // x264 preset names (ultrafast...) are invalid for NVENC;
                // p4 keeps encode off the critical path on a P620 while
                // holding quality. Explicit p1-p7 from the user is kept.
                opt_value_str = "p4";
            } else if (opt_name_str == "tune") {
                continue;
            }
        }"""
assert src.count(old2) == 1, f"anchor2 count={src.count(old2)}"
src = src.replace(old2, new2)

# --- Anchor 3: real-open failure retries libx264 in the same task --------
# The probe (anchor 1) opens at 30 fps with no hw_device_ctx and none of
# the task's rate-control/GOP/framerate settings, so it can pass while the
# real open fails (seen on Quadro P620: "Using h264_nvenc" then "Cannot
# open video encoder" on every task). Never fail the task for that: rebuild
# the context as libx264 with the same settings and open again.
old3 = """    // Open the encoder
    if ((ret = avcodec_open2(enc_ctx_, encoder, nullptr)) < 0) {
        logger()->error("Cannot open video encoder");
        return ret;
    }"""
new3 = """    // Open the encoder
    if ((ret = avcodec_open2(enc_ctx_, encoder, nullptr)) < 0) {
        if (!using_nvenc) {
            logger()->error("Cannot open video encoder");
            return ret;
        }
        logger()->warn(
            "h264_nvenc failed to open for this task, retrying with libx264"
        );
        const AVCodec *x264 = avcodec_find_encoder_by_name("libx264");
        if (x264 == nullptr) {
            logger()->error("Cannot open video encoder");
            return ret;
        }
        AVCodecContext *retry = avcodec_alloc_context3(x264);
        if (retry == nullptr) {
            logger()->error("Cannot open video encoder");
            return ret;
        }
        // Same task settings as the failed NVENC context, except
        // hw_device_ctx: a non-CUDA device context is a prime suspect in
        // the NVENC open failure and libx264 does not need it.
        retry->width = enc_ctx_->width;
        retry->height = enc_ctx_->height;
        retry->pix_fmt = enc_ctx_->pix_fmt;
        retry->time_base = enc_ctx_->time_base;
        retry->framerate = enc_ctx_->framerate;
        retry->bit_rate = enc_ctx_->bit_rate;
        retry->rc_buffer_size = enc_ctx_->rc_buffer_size;
        retry->rc_min_rate = enc_ctx_->rc_min_rate;
        retry->rc_max_rate = enc_ctx_->rc_max_rate;
        retry->qmin = enc_ctx_->qmin;
        retry->qmax = enc_ctx_->qmax;
        retry->gop_size = enc_ctx_->gop_size;
        retry->max_b_frames = enc_ctx_->max_b_frames;
        retry->keyint_min = enc_ctx_->keyint_min;
        retry->refs = enc_ctx_->refs;
        retry->thread_count = enc_ctx_->thread_count;
        retry->delay = enc_ctx_->delay;
        retry->color_range = enc_ctx_->color_range;
        retry->color_primaries = enc_ctx_->color_primaries;
        retry->color_trc = enc_ctx_->color_trc;
        retry->colorspace = enc_ctx_->colorspace;
        retry->chroma_sample_location = enc_ctx_->chroma_sample_location;
        retry->sample_aspect_ratio = enc_ctx_->sample_aspect_ratio;
        retry->flags = enc_ctx_->flags;
        for (const auto &[opt_name, opt_value] : enc_cfg.extra_opts) {
            std::string opt_name_str = fsutils::wstring_to_u8string(opt_name);
            std::string opt_value_str = fsutils::wstring_to_u8string(opt_value);
            av_opt_set(
                retry->priv_data, opt_name_str.c_str(), opt_value_str.c_str(), 0
            );
        }
        avcodec_free_context(&enc_ctx_);
        enc_ctx_ = retry;
        encoder = x264;
        using_nvenc = false;
        if ((ret = avcodec_open2(enc_ctx_, encoder, nullptr)) < 0) {
            logger()->error("Cannot open video encoder");
            return ret;
        }
        logger()->info("Using libx264 encoder (NVENC open failed)");
    }"""
assert src.count(old3) == 1, f"anchor3 count={src.count(old3)}"
src = src.replace(old3, new3)

path.write_text(src, encoding="utf-8")
print(f"patched {path}: NVENC-first H.264 with libx264 fallback")
