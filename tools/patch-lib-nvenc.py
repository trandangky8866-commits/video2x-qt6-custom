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

path.write_text(src, encoding="utf-8")
print(f"patched {path}: NVENC-first H.264 with libx264 fallback")
