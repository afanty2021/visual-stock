#!/usr/bin/env bash
# 一键安装（macOS / Linux）
#
#   curl -fsSL https://raw.githubusercontent.com/Benboerba620/visual-stock/main/install.sh | bash
#
# 也可以在下载好的项目文件夹里运行：bash install.sh
# 做的事：找 Python 3.11+ → 下载项目（已在项目里就跳过）→ 建独立的 Python 环境 .venv
#        → 装依赖 → 检查配置 → 用真实数据跑 20 家典型公司 → 打开看板。
# 不想最后自动打开看板（例如让 AI 代装时）：加 --no-serve，或设环境变量 AVR_NO_SERVE=1。
# 卸载：删掉整个项目文件夹即可，不会改动系统里的任何东西。
set -u

REPO="Benboerba620/visual-stock"
NAME="visual-stock"
MIRROR="https://pypi.tuna.tsinghua.edu.cn/simple"
SERVE=1
for a in "$@"; do [ "$a" = "--no-serve" ] && SERVE=0; done
[ "${AVR_NO_SERVE:-0}" = "1" ] && SERVE=0

say() { printf '\n==> %s\n' "$1"; }
fail() { printf '\n[没装好] %s\n' "$1" >&2; exit 1; }

# 1. 找 Python 3.11.5 或更新的版本（akshare 钉版 1.20.76 的 Requires-Python 硬性要求）
say "第 1 步：找 Python 3.11+"
PY=""
for c in python3 python; do
  if command -v "$c" >/dev/null 2>&1 &&
     "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11, 5) else 1)' >/dev/null 2>&1; then
    PY="$c"; break
  fi
done
if [ -z "$PY" ]; then
  if [ "$(uname)" = "Darwin" ]; then
    fail "没找到可用的 Python。Mac 上：如果刚才弹出窗口让你安装「命令行开发者工具」，点「安装」，装完再运行一次这条命令；或者到 https://www.python.org/downloads/ 下载安装 Python 3.12，再运行一次。"
  fi
  fail "没找到 Python 3.11+（需 3.11.5 以上，akshare 依赖的硬性要求）。请先安装（Ubuntu/Debian：sudo apt install python3 python3-venv），再运行一次。"
fi
echo "用 $("$PY" --version 2>&1)（$(command -v "$PY")）"

# 2. 拿到项目文件
say "第 2 步：准备项目文件"
HERE=""
if [ -f "./avr/__init__.py" ]; then
  HERE="$(pwd)"
elif [ -n "${BASH_SOURCE:-}" ] && [ -f "$(dirname "${BASH_SOURCE[0]}")/avr/__init__.py" ]; then
  HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
elif [ -f "./$NAME/avr/__init__.py" ]; then
  HERE="$(pwd)/$NAME"
  echo "已有 ${HERE}，直接用它（要更新代码：cd 进去运行 git pull）"
else
  # 国内直连 GitHub 时好时坏：git 下载试两次（太慢就断开重来），不行再下载压缩包（curl 自己重试三次）
  GOT=0
  [ -e "$NAME" ] && fail "当前文件夹里已经有 ${NAME}，但不是完整的项目（可能是上次没下载完）。把它删掉或换一个文件夹，再运行一次。"
  if git --version >/dev/null 2>&1; then
    for i in 1 2; do
      rm -rf "$NAME"
      if git -c http.lowSpeedLimit=1000 -c http.lowSpeedTime=30 clone --depth 1 "https://github.com/$REPO.git" "$NAME"; then GOT=1; break; fi
      echo "git 下载没成功（第 $i 次）"
    done
    [ "$GOT" = "1" ] || rm -rf "$NAME"
  fi
  if [ "$GOT" != "1" ]; then
    echo "改为下载压缩包"
    rm -rf "$NAME-main"
    curl -fsSL --retry 3 --connect-timeout 20 --max-time 300 "https://codeload.github.com/$REPO/tar.gz/refs/heads/main" | tar xz ||
      fail "下载失败：连 GitHub 不稳定。过几分钟再运行一次；还不行就开代理。"
    mv "$NAME-main" "$NAME"
  fi
  HERE="$(pwd)/$NAME"
fi
cd "$HERE" || fail "进不去 $HERE"
echo "项目在：$HERE"

# 3. 独立的 Python 环境，不影响系统里的其他软件
say "第 3 步：建立独立的 Python 环境（.venv）"
if [ ! -x ".venv/bin/python" ]; then
  "$PY" -m venv .venv || fail "建不了 Python 环境。Ubuntu/Debian 请先运行：sudo apt install python3-venv"
fi
VPY="$HERE/.venv/bin/python"

say "第 4 步：安装依赖（第一次约 1~3 分钟）"
"$VPY" -m pip install -q --upgrade pip >/dev/null 2>&1 || true
if ! "$VPY" -m pip install -q -r requirements.txt; then
  echo "从默认源安装失败，换清华镜像再试一次"
  "$VPY" -m pip install -q -r requirements.txt -i "$MIRROR" || fail "依赖装不上。把上面的报错发给你的 AI 或提 issue。"
fi

say "第 5 步：检查配置，装入随项目附带的数据快照（完整股票池的真实结果）"
"$VPY" -m avr check || fail "配置检查没通过，看上面的说明。"
if ! "$VPY" -m avr snapshot; then
  # 快照缺失或损坏时：现取 20 家典型公司；再不行才用虚构演示
  if [ "${AVR_NO_SAMPLE:-0}" = "1" ] || ! "$VPY" -m avr run --sample; then
    say "真实数据没取到，先生成一份虚构公司的演示结果；网络好了再运行 ./avr.sh run --sample"
    "$VPY" -m avr demo || fail "生成演示结果失败，看上面的报错。"
  fi
fi
chmod +x avr.sh 2>/dev/null || true

cat <<EOF

装好了。以后在项目文件夹里这样用：
  cd "$HERE"
  ./avr.sh                    打开看板
  ./avr.sh run                用最新数据重跑完整股票池（快照里没过期的数据接着用）
  ./avr.sh run --sample       只跑 20 家典型公司（约 1~3 分钟）
  ./avr.sh check              改完规则后检查
EOF

if [ "$SERVE" = "1" ]; then
  say "打开看板（按 Ctrl+C 关闭）"
  exec "$VPY" -m avr serve --open
fi
