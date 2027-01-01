import io
import shutil
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path

import streamlit as st

st.set_page_config(page_title="모바일 영상 인코더", layout="centered")
st.title("영상 인코더 (H.264 / AAC)")
st.caption("갤러리나 내 파일에서 영상을 직접 선택해 인코딩하고 내려받으세요.")

ffmpeg_path = shutil.which("ffmpeg")
if not ffmpeg_path:
    st.error(
        "시스템에서 `ffmpeg`를 찾을 수 없습니다. "
        "Streamlit Cloud 배포 시 저장소 루트의 `packages.txt`에 `ffmpeg`를 추가해 주세요."
    )
    st.stop()

# 세션 상태 초기화 (다운로드 버튼을 눌러도 결과가 사라지지 않게 저장)
if "encoded_results" not in st.session_state:
    st.session_state.encoded_results = []
if "encoded_zip" not in st.session_state:
    st.session_state.encoded_zip = None

with st.expander("인코딩 설정", expanded=False):
    video_bitrate = st.text_input("비디오 비트레이트 (-b:v)", value="2883k")
    max_bitrate = st.text_input("최대 비트레이트 (-maxrate)", value="3200k")
    buf_size = st.text_input("버퍼 크기 (-bufsize)", value="5766k")
    preset = st.selectbox(
        "프리셋 (-preset)",
        options=["ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower"],
        index=5,  # medium
    )
    audio_bitrate = st.text_input("오디오 비트레이트 (-b:a)", value="128k")
    audio_rate = st.selectbox("샘플레이트 (-ar)", options=["44100", "48000"], index=0)

uploaded_files = st.file_uploader(
    "영상 선택 (갤러리 / 내 파일)",
    type=["mp4", "mov", "mkv", "avi", "webm"],
    accept_multiple_files=True,
    help="여러 개를 한 번에 선택할 수 있습니다.",
)

start_btn = st.button(
    "인코딩 시작",
    type="primary",
    use_container_width=True,
    disabled=not uploaded_files,
)

# 1) 인코딩 실행 (결과를 session_state에 저장)
if start_btn and uploaded_files:
    st.session_state.encoded_results = []
    st.session_state.encoded_zip = None

    temp_root = Path(tempfile.mkdtemp(prefix="ffmpeg_mobile_"))
    input_dir = temp_root / "input"
    output_dir = temp_root / "output"
    input_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    total = len(uploaded_files)
    overall_bar = st.progress(0.0)
    results = []

    for idx, uf in enumerate(uploaded_files, start=1):
        in_path = input_dir / uf.name
        out_name = f"{Path(uf.name).stem}.mp4"
        out_path = output_dir / out_name

        raw_bytes = uf.getbuffer()
        orig_mb = len(raw_bytes) / (1024 * 1024)
        in_path.write_bytes(raw_bytes)

        start_time = time.time()
        st.subheader(f"[{idx}/{total}] {uf.name}")
        status_box = st.empty()
        log_box = st.empty()

        cmd = [
            ffmpeg_path,
            "-y",
            "-i", str(in_path),
            "-c:v", "libx264",
            "-b:v", video_bitrate,
            "-maxrate", max_bitrate,
            "-bufsize", buf_size,
            "-preset", preset,
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-b:a", audio_bitrate,
            "-ar", audio_rate,
            "-movflags", "+faststart",
            str(out_path),
        ]

        process = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )

        last_status = "인코딩 시작 중..."
        error_lines = []

        while True:
            line = process.stderr.readline()
            if not line and process.poll() is not None:
                break
            if line:
                line_strip = line.strip()
                error_lines.append(line_strip)
                if "time=" in line_strip and ("frame=" in line_strip or "bitrate=" in line_strip):
                    last_status = line_strip
                elapsed = time.time() - start_time
                status_box.info(f"경과: {elapsed:.1f}초 | {last_status}")

        elapsed = time.time() - start_time

        if process.returncode == 0 and out_path.exists():
            out_bytes = out_path.read_bytes()
            new_mb = len(out_bytes) / (1024 * 1024)
            ratio = (1 - new_mb / orig_mb) * 100 if orig_mb > 0 else 0.0
            status_box.success(
                f"완료 ({elapsed:.1f}초) — {orig_mb:.1f} MB → {new_mb:.1f} MB ({ratio:.1f}% 감소)"
            )
            results.append((out_name, out_bytes, orig_mb, new_mb, ratio))
        else:
            status_box.error(f"실패: {uf.name}")
            log_box.code("\n".join(error_lines[-15:]), language="text")

        overall_bar.progress(idx / total)

    shutil.rmtree(temp_root, ignore_errors=True)

    # 세션 상태에 결과 저장
    if results:
        zip_buf = io.BytesIO()
        with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for out_name, out_bytes, *_ in results:
                zf.writestr(out_name, out_bytes)
        st.session_state.encoded_results = results
        st.session_state.encoded_zip = zip_buf.getvalue()

# 2) 다운로드 영역 (if start_btn 바깥에 두어 개별 다운로드 후에도 화면 유지)
if st.session_state.encoded_results:
    results = st.session_state.encoded_results
    st.divider()
    st.subheader("다운로드")

    if st.session_state.encoded_zip:
        st.download_button(
            label=f"전체 ZIP 다운로드 ({len(results)}개)",
            data=st.session_state.encoded_zip,
            file_name="encoded_videos.zip",
            mime="application/zip",
            key="dl_all_zip",
            use_container_width=True,
        )

    for idx, (out_name, out_bytes, orig_mb, new_mb, ratio) in enumerate(results):
        st.download_button(
            label=f"{out_name} ({orig_mb:.1f} MB → {new_mb:.1f} MB, {ratio:.1f}%↓)",
            data=out_bytes,
            file_name=out_name,
            mime="video/mp4",
            key=f"dl_{idx}_{out_name}",
            use_container_width=True,
        )

    if st.button("결과 초기화", use_container_width=True):
        st.session_state.encoded_results = []
        st.session_state.encoded_zip = None
        st.rerun()
