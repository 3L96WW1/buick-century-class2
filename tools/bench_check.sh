#!/bin/bash
# 台架一键自检：Pico 串口 → 发心跳 → 分析仪抓 B2 → 解码验证
#
# 用法: ./bench_check.sh [秒数]     默认 3 秒
#
# 前提：Pico 已烧 vpw_heartbeat，分析仪接在分压后的 D0。
set -u
DIR="$(cd "$(dirname "$0")" && pwd)"
CLI="$HOME/cluster-lab/downloads/sigrok-cli-linux/run.sh"
CAP="$HOME/cluster-lab/captures"
PORT="${PICO_PORT:-/dev/ttyACM0}"
SECS="${1:-3}"

echo "== 1. 检查 Pico ($PORT) =="
if [ ! -e "$PORT" ]; then
  echo "✗ 找不到 $PORT。检查 USB 线，或换口后重试。"
  exit 1
fi

RESP=$(python3 - "$PORT" <<'PY'
import sys, time
try:
    import serial
    s = serial.Serial(sys.argv[1], 115200, timeout=0.6)
    time.sleep(0.3); s.reset_input_buffer()
    s.write(b'STATUS\n'); time.sleep(0.6)
    out = s.read(400).decode(errors='replace').strip()
    s.close()
    print(out)
except Exception as e:
    print('ERR', e)
PY
)
if [ -z "$RESP" ] || [[ "$RESP" == ERR* ]]; then
  echo "✗ Pico 没回应：$RESP"
  echo "  → 按住 BOOTSEL 插 USB 后重新烧录："
  echo "    ~/cluster-lab/tools/arduino/arduino-cli upload -p $PORT \\"
  echo "      --fqbn rp2040:rp2040:rpipico \\"
  echo "      $DIR/../firmware/rp2040/vpw_heartbeat"
  exit 2
fi
echo "✓ $RESP"

echo "== 2. 抓 ${SECS}s 并同时发心跳 =="
STAMP=$(date +%Y%m%d_%H%M%S)
BASE="$CAP/bench_check_${STAMP}"
mkdir -p "$CAP"
"$CLI" -d fx2lafw --config samplerate=2000000 --channels D0 \
       --time $((SECS * 1000)) -o "${BASE}.sr" >/dev/null 2>&1 &
CAP_PID=$!
sleep 0.4

python3 - "$PORT" <<'PY'
import sys, time
import serial
s = serial.Serial(sys.argv[1], 115200, timeout=0.5)
s.write(b'HB ON\n'); time.sleep(0.5)
print(s.read(200).decode(errors='replace').strip())
time.sleep(2.5)
s.write(b'HB OFF\n'); time.sleep(0.3)
print(s.read(200).decode(errors='replace').strip())
s.close()
PY

wait $CAP_PID
echo "✓ 抓包: ${BASE}.sr"

echo "== 3. 解码 =="
"$CLI" -i "${BASE}.sr" -O csv -o "${BASE}.csv" >/dev/null 2>&1
python3 "$DIR/vpw_class2.py" "${BASE}.csv" | head -20
echo
python3 "$DIR/vpw_class2.py" "${BASE}.csv" --stats | head -8
