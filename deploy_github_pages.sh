#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
REPO_NAME="${1:-carbonpulse-qianyu}"

echo "============================================================"
echo " 碳脉·千舆 (CarbonPulse-Qianyu) · GitHub + GitHub Pages 一键部署"
echo " 作者：高超（复旦大学 & 长安大学）"
echo "============================================================"

if ! command -v gh >/dev/null 2>&1; then
  echo "未检测到 gh CLI，请先安装：brew install gh"
  exit 1
fi

if ! gh auth status >/dev/null 2>&1; then
  echo "[1/4] 检测到尚未登录 GitHub，正在启动浏览器授权登录..."
  gh auth login --web --git-protocol https
fi

OWNER="$(gh api user -q .login)"
REPO_URL="https://github.com/${OWNER}/${REPO_NAME}"
PAGES_URL="https://${OWNER}.github.io/${REPO_NAME}/"

echo "[2/4] 创建并推送 GitHub 公开仓库：${REPO_URL}"
if gh repo view "${OWNER}/${REPO_NAME}" >/dev/null 2>&1; then
  git remote remove origin 2>/dev/null || true
  git remote add origin "${REPO_URL}.git"
  git push -u origin main --force
else
  gh repo create "${REPO_NAME}" --public \
    --description "碳脉·千舆 (CarbonPulse-Qianyu)：基于高德千舆官方 MCP 的城市道路交通碳排诊断与零碳走廊规划空间智能体（复旦大学 & 长安大学 高超）" \
    --homepage "${PAGES_URL}" \
    --source=. --remote=origin --push
fi

echo "[3/4] 自动开启 GitHub Pages (分支: main, 目录: /docs)..."
gh api -X POST "repos/${OWNER}/${REPO_NAME}/pages" \
  -f "source[branch]=main" \
  -f "source[path]=/docs" >/dev/null 2>&1 || \
gh api -X PUT "repos/${OWNER}/${REPO_NAME}/pages" \
  -f "source[branch]=main" \
  -f "source[path]=/docs" >/dev/null 2>&1 || true

echo "[4/4] 将在线体验网址写入 README.md 并同步..."
python3 - <<PY
from pathlib import Path
p = Path("README.md")
txt = p.read_text(encoding="utf-8")
live_line = f"- **🚀 在线互动体验网址（点击直达）**：[${PAGES_URL}](${PAGES_URL})"
if "${PAGES_URL}" not in txt:
    txt = txt.replace(
        "- **在线互动网页**：部署到 GitHub Pages 后即可直接通过浏览器点击体验（支持上海、北京、西安、南昌、榆林横山多城切换、原生高德 GCJ-02 暗夜/标准/卫星底图、What-If 反事实政策推演、碳脉 Agent 透明编排与 Markdown 决策报告一键导出）。",
        live_line + "\n- **💻 GitHub 源码仓库**：[${REPO_URL}](${REPO_URL})"
    )
    p.write_text(txt, encoding="utf-8")
PY

if ! git diff --quiet README.md; then
  git add README.md
  git commit -m "docs: add live GitHub Pages demo link"
  git push origin main
fi

echo ""
echo "============================================================"
echo " ✅ 部署完成！（GitHub Pages 首次构建约需 30–60 秒生效）"
echo " 🌐 在线体验网页链接（填大赛官网）：${PAGES_URL}"
echo " 💻 GitHub 源码仓库链接：${REPO_URL}"
echo "============================================================"
