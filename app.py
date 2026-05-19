import re
import io
import csv
import requests
from urllib.parse import unquote
from datetime import datetime
from flask import Flask, request, jsonify, render_template_string, send_file

app = Flask(__name__)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X) "
                  "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.0 Mobile/15E148 Safari/604.1"
}

URL_PATTERN = re.compile(
    r"https?://(?:"
    r"v\.douyin\.com/[A-Za-z0-9_\-]+/?"
    r"|www\.douyin\.com/user/[A-Za-z0-9_\-]+"
    r"|xhslink\.com/[A-Za-z0-9/_\-]+"
    r"|www\.xiaohongshu\.com/user/profile/[a-f0-9]+"
    r")"
)

DOUYIN_ID_PATTERN = re.compile(r"/user/([A-Za-z0-9_\-]+)")
XHS_ID_PATTERN = re.compile(r"/user/profile/([a-f0-9]+)", re.IGNORECASE)


def detect_platform(url: str) -> str:
    if "douyin.com" in url:
        return "douyin"
    if "xiaohongshu.com" in url or "xhslink.com" in url:
        return "xhs"
    return "unknown"


def extract_xhs_id(url: str):
    m = XHS_ID_PATTERN.search(url)
    if m:
        return m.group(1)
    decoded = unquote(url)
    m = XHS_ID_PATTERN.search(decoded)
    if m:
        return m.group(1)
    return None


def resolve(url: str) -> str:
    platform = detect_platform(url)

    if platform == "douyin":
        m = DOUYIN_ID_PATTERN.search(url)
        if m and "www.douyin.com" in url:
            return f"https://www.douyin.com/user/{m.group(1)}"
    elif platform == "xhs":
        if "xiaohongshu.com/user/profile/" in url and "xhslink" not in url:
            uid = extract_xhs_id(url)
            if uid:
                return f"https://www.xiaohongshu.com/user/profile/{uid}"

    try:
        r = requests.get(url, headers=HEADERS, allow_redirects=True, timeout=10)
        final_url = r.url

        if platform == "douyin":
            m = DOUYIN_ID_PATTERN.search(final_url)
            if m:
                return f"https://www.douyin.com/user/{m.group(1)}"
        elif platform == "xhs":
            uid = extract_xhs_id(final_url)
            if uid:
                return f"https://www.xiaohongshu.com/user/profile/{uid}"
            uid = extract_xhs_id(r.text[:20000])
            if uid:
                return f"https://www.xiaohongshu.com/user/profile/{uid}"

        return f"[未识别为用户主页] {final_url}"
    except Exception as e:
        return f"[请求失败] {e}"


def batch_resolve(text: str):
    urls = URL_PATTERN.findall(text)
    seen = set()
    results = []
    for u in urls:
        if u in seen:
            continue
        seen.add(u)
        results.append({
            "input": u,
            "platform": detect_platform(u),
            "output": resolve(u),
        })
    return results


def build_csv_bytes(results) -> bytes:
    """生成带 BOM 的 CSV，Excel 双击直接识别中文。"""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["平台", "原输入", "长链"])
    platform_map = {"douyin": "抖音", "xhs": "小红书", "unknown": "未知"}
    for r in results:
        writer.writerow([platform_map.get(r["platform"], r["platform"]), r["input"], r["output"]])
    # \ufeff = BOM，确保 Excel 用 UTF-8 打开
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


PAGE = """
<!doctype html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>抖音 / 小红书 短链 → 长链 转换器</title>
<style>
  body{font-family:-apple-system,Segoe UI,sans-serif;max-width:900px;margin:30px auto;padding:0 16px;color:#222}
  h1{font-size:22px}
  textarea{width:100%;height:220px;padding:10px;font-size:14px;border:1px solid #ccc;border-radius:8px}
  button{margin-top:10px;margin-right:8px;padding:10px 18px;font-size:14px;background:#000;color:#fff;border:0;border-radius:8px;cursor:pointer}
  button:disabled{opacity:.5;cursor:not-allowed}
  table{width:100%;border-collapse:collapse;margin-top:20px;font-size:13px}
  th,td{border:1px solid #eee;padding:8px;text-align:left;word-break:break-all;vertical-align:top}
  th{background:#fafafa}
  .light{background:#f0f0f0;color:#222;border:1px solid #ddd}
  .tag{display:inline-block;padding:2px 8px;border-radius:4px;font-size:12px;color:#fff}
  .tag-douyin{background:#000}
  .tag-xhs{background:#ff2442}
  .tag-unknown{background:#888}
  .err{color:#c00}
  .uploadbox{margin-top:14px;padding:12px;border:1px dashed #bbb;border-radius:8px;background:#fafafa;font-size:14px}
  .uploadbox input[type=file]{margin-left:8px}
  #status{margin-top:8px;color:#666;font-size:13px}
</style>
</head>
<body>
  <h1>🎵 抖音 / 📕 小红书 短链 → 长链 转换器</h1>
  <p>支持混合粘贴 / 上传 txt 文件批量处理。识别格式：<br>
  • <code>v.douyin.com/xxx</code>（含尾巴垃圾字符也行）<br>
  • <code>xhslink.com/m/xxx</code><br>
  • 已经是 <code>www.douyin.com/user/...</code> 或 <code>www.xiaohongshu.com/user/profile/...</code> 的长链</p>

  <textarea id="inp" placeholder="粘贴在这里..."></textarea>

  <div class="uploadbox">
    📄 或上传 txt 文件（每行一个链接，或随意混合都行）：
    <input type="file" id="file" accept=".txt,text/plain">
    <button class="light" onclick="loadFile()">载入到上方文本框</button>
  </div>

  <div>
    <button id="btn" onclick="run()">🔄 转换</button>
    <button class="light" onclick="copyAll()">📋 复制全部长链</button>
    <button class="light" onclick="downloadCsv()">⬇️ 下载 Excel (CSV)</button>
    <button class="light" onclick="clearAll()">🧹 清空</button>
  </div>
  <div id="status"></div>
  <div id="out"></div>

<script>
function setStatus(s){ document.getElementById('status').textContent = s || ''; }

function loadFile(){
  const f = document.getElementById('file').files[0];
  if(!f){ alert('请先选择文件'); return; }
  const reader = new FileReader();
  reader.onload = e => {
    const cur = document.getElementById('inp').value;
    document.getElementById('inp').value = (cur ? cur + '\\n' : '') + e.target.result;
    setStatus('已载入文件：' + f.name);
  };
  reader.readAsText(f, 'utf-8');
}

async function run(){
  const btn=document.getElementById('btn');
  btn.disabled=true; btn.textContent='处理中...';
  setStatus('正在解析，链接较多时请稍候…');
  const text=document.getElementById('inp').value;
  try{
    const res=await fetch('/api/convert',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text})});
    const data=await res.json();
    let html=`<p>共识别 ${data.length} 条（已去重）</p><table><tr><th>平台</th><th>原输入</th><th>长链</th></tr>`;
    data.forEach(r=>{
      const tagClass = r.platform==='douyin'?'tag-douyin':r.platform==='xhs'?'tag-xhs':'tag-unknown';
      const tagText  = r.platform==='douyin'?'抖音':r.platform==='xhs'?'小红书':'未知';
      const isErr = r.output.startsWith('[');
      html+=`<tr>
        <td><span class="tag ${tagClass}">${tagText}</span></td>
        <td>${r.input}</td>
        <td class="${isErr?'err':''}">${r.output}</td>
      </tr>`;
    });
    html+='</table>';
    document.getElementById('out').innerHTML=html;
    window._results=data;
    setStatus('✅ 完成，共 ' + data.length + ' 条');
  }catch(e){
    setStatus('❌ 出错：' + e.message);
  }finally{
    btn.disabled=false; btn.textContent='🔄 转换';
  }
}

function copyAll(){
  if(!window._results || !window._results.length){ alert('请先转换'); return; }
  const txt=window._results.map(r=>r.output).join('\\n');
  navigator.clipboard.writeText(txt).then(()=>setStatus('📋 已复制 '+window._results.length+' 条长链'));
}

async function downloadCsv(){
  if(!window._results || !window._results.length){ alert('请先转换'); return; }
  const res = await fetch('/api/export', {
    method:'POST',
    headers:{'Content-Type':'application/json'},
    body: JSON.stringify({results: window._results})
  });
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = res.headers.get('X-Filename') || 'links.csv';
  document.body.appendChild(a); a.click(); a.remove();
  URL.revokeObjectURL(url);
  setStatus('⬇️ 已下载 CSV，Excel 双击即可打开');
}

function clearAll(){
  document.getElementById('inp').value='';
  document.getElementById('out').innerHTML='';
  window._results=null;
  setStatus('已清空');
}
</script>
</body>
</html>
"""


@app.route("/")
def index():
    return render_template_string(PAGE)


@app.route("/api/convert", methods=["POST"])
def api_convert():
    text = request.json.get("text", "")
    return jsonify(batch_resolve(text))


@app.route("/api/export", methods=["POST"])
def api_export():
    results = request.json.get("results", [])
    data = build_csv_bytes(results)
    filename = f"links_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    resp = send_file(
        io.BytesIO(data),
        mimetype="text/csv; charset=utf-8",
        as_attachment=True,
        download_name=filename,
    )
    resp.headers["X-Filename"] = filename
    resp.headers["Access-Control-Expose-Headers"] = "X-Filename"
    return resp


if __name__ == "__main__":
    import os
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)