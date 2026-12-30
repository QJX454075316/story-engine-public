"""Generate a portable HTML report from the measured JSON results."""
from html import escape
import json
from pathlib import Path


def main():
    directory=Path("results")
    d=json.loads((directory/"showcase.json").read_text(encoding="utf-8"))
    t=json.loads((directory/"tests.json").read_text(encoding="utf-8"))
    ck=d["checkpoint"]; ctx=d["context"]; sch=d["scheduling"]; mt=d["mcp"]; test=t["total"]
    def esc(value): return escape(str(value))
    def metric(label,value,note): return f'<article><p class="label">{esc(label)}</p><strong>{esc(value)}</strong><p>{esc(note)}</p></article>'
    metrics="".join([
        metric("故障恢复",f'{ck["successful"]}/{ck["total"]}',"真实 Checkpoint / 模拟业务阶段"),
        metric("重复阶段减少",f'{ck["avoided_fraction"]:.0%}',f'跳过 {ck["repeat_stage_executions_avoided"]}/{ck["full_restart_baseline"]} 个阶段'),
        metric("选定测试",f'{test["passed"]}/{test["run"]}',f'{test["failures"]} failures / {test["errors"]} errors / {test["skipped"]} skipped'),
        metric("MCP 工具",len(mt["tools"]),"本地 stdio，默认禁写"),
    ])
    def tags(items):
        return " ".join(f'<code>{esc(x)}</code>' for x in items)
    batches="".join(f'<div class="batch"><span>Batch {i+1}</span>{tags(b)}</div>' for i,b in enumerate(sch["batches"]))
    rows="".join("<tr><td>"+esc(c["stage"])+"</td><td>"+esc(c["exception"])+"</td><td>"+esc(c.get("skipped","—"))+"</td><td>"+esc(c.get("reexecuted","—"))+"</td><td class='"+("ok" if c["success"] else "bad")+"'>"+("PASS" if c["success"] else "FAIL")+"</td></tr>" for c in ck["cases"])
    test_rows="".join(f"<tr><td>{esc(k)}</td><td>{v['run']}</td><td>{v['passed']}</td><td>{v['failures']+v['errors']}</td><td>{v['skipped']}</td></tr>" for k,v in t["groups"].items())
    after_width=100*ctx["after"]/max(1,ctx["before"])
    budget_width=100*ctx["budget"]/max(1,ctx["before"])
    page=f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Story Engine | Core validation</title>
<style>
:root{{color-scheme:light;--bg:#f5f7fa;--ink:#182333;--muted:#546479;--line:#dce3eb;--accent:#0f766e;--card:#fff}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:15px/1.6 system-ui,-apple-system,"Segoe UI","Microsoft YaHei",sans-serif}}main{{max-width:1120px;margin:auto;padding:40px 22px 48px}}header{{padding:0 0 20px;border-bottom:1px solid var(--line)}}h1{{font-size:clamp(26px,4vw,40px);letter-spacing:-.04em;line-height:1.25;margin:0 0 10px}}h2{{font-size:19px;margin:0 0 15px}}p{{margin:5px 0;color:var(--muted)}}.grid{{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin:20px 0}}article,section{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:18px}}article strong{{font-size:30px;letter-spacing:-.035em;color:var(--accent);line-height:1.5;display:block}}.label{{font-weight:650;color:var(--ink)}}section{{margin-bottom:14px}}.twocol{{display:grid;grid-template-columns:1fr 1fr;gap:14px}}.steps{{display:flex;flex-wrap:wrap;gap:6px;align-items:center}}code{{font:13px/1.5 ui-monospace,Consolas,monospace;display:inline-block;overflow-wrap:anywhere;max-width:100%;padding:4px 7px;background:#edf2f6;color:#224158;border-radius:5px}}.batch{{padding:9px 0;border-bottom:1px solid var(--line)}}.batch:last-child{{border:0}}.batch span{{font-weight:650;display:block;color:var(--muted);font-size:12px;margin-bottom:3px}}.bar{{height:18px;border-radius:4px;background:#e9eef4;overflow:hidden;margin:4px 0 12px}}.fill{{height:100%;background:#7f9aba}}.fill.after{{background:var(--accent)}}.fill.budget{{background:#9eaec1}}table{{width:100%;border-collapse:collapse;text-align:left;font-variant-numeric:tabular-nums}}th,td{{padding:9px 8px;border-bottom:1px solid var(--line)}}th{{font-size:13px;color:var(--muted)}}.scroll{{overflow-x:auto}}.ok{{color:var(--accent);font-weight:700}}.bad{{color:#b91c1c;font-weight:700}}.note{{font-size:13px}}footer{{color:var(--muted);font-size:13px;margin-top:18px}}@media(max-width:750px){{.grid{{grid-template-columns:1fr 1fr}}.twocol{{grid-template-columns:1fr}}main{{padding-top:22px}}}}@media print{{body{{background:#fff}}main{{max-width:none}}section,article{{break-inside:avoid}}}}
</style></head><body><main>
<header><h1>Story Engine · Core validation</h1><p>长程任务工程展示 / 离线合成输入 / 真实核心执行路径</p></header>
<div class="grid">{metrics}</div>
<section><h2>目标驱动任务规划</h2><div class="steps">{" <span>→</span> ".join(f"<code>{esc(v)}</code>" for v in d["goal_planning"]["steps"])}</div><p>空作品前置资产规划；不使用外部模型。</p></section>
<div class="twocol"><section><h2>资源感知调度</h2>{batches}<p>模拟领域操作；实际同时活跃任务峰值 <b>{sch["peak_active"]}</b>，冲突或未知任务拆批。</p></section>
<section><h2>上下文预算</h2><p>裁剪前 · {ctx["before"]} estimated tokens</p><div class="bar"><div class="fill" style="width:100%"></div></div><p>预算 · {ctx["budget"]}</p><div class="bar"><div class="fill budget" style="width:{budget_width:.2f}%"></div></div><p>裁剪后 · {ctx["after"]}</p><div class="bar"><div class="fill after" style="width:{after_width:.2f}%"></div></div><p class="note">启发式 token 估算；排除层：{esc(", ".join(ctx["excluded"]))}。</p></section></div>
<section><h2>Checkpoint 故障注入矩阵</h2><p>每次故障后创建新执行器并读取真实文件 Checkpoint，再验证恢复序列。重跑基准为每个案例 5 次阶段执行。</p><div class="scroll"><table><thead><tr><th>故障阶段</th><th>模拟异常</th><th>跳过阶段</th><th>续跑阶段</th><th>验证</th></tr></thead><tbody>{rows}</tbody></table></div></section>
<div class="twocol"><section><h2>本地 MCP 工具</h2>{tags(mt["tools"])}<p>越界路径拒绝：{esc(mt["outside_workspace_rejected"])}；默认写入拒绝：{esc(mt["write_by_default_rejected"])}。</p><p class="note">单工作区可信本地演示，不是生产级安全沙箱。</p></section>
<section><h2>LLM policy</h2><p>真实 CircuitBreaker 对模拟失败执行阈值控制。</p><table><tbody><tr><td>一次失败后允许</td><td class="ok">{esc(d["policy"]["allow_after_one_failure"])}</td></tr><tr><td>两次失败后允许</td><td>{esc(d["policy"]["allow_after_two_failures"])}</td></tr><tr><td>成功重置后允许</td><td class="ok">{esc(d["policy"]["allow_after_reset"])}</td></tr></tbody></table></section></div>
<section><h2>自动化测试</h2><div class="scroll"><table><thead><tr><th>Suite</th><th>运行</th><th>通过</th><th>失败/错误</th><th>跳过</th></tr></thead><tbody>{test_rows}</tbody></table></div></section>
<footer>数据来源：showcase.json / tests.json。仅为离线选定测试与合成验证，不代表真实模型质量、服务 SLA、时间节省或全仓库测试覆盖率。真实模型/向量数据库及桌面端未纳入本次验证。公开工程展示版；授权信息请见仓库说明。</footer>
</main></body></html>"""
    (directory/"demo.html").write_text(page,encoding="utf-8")
    print("Generated",directory/"demo.html")


if __name__=="__main__":
    main()
