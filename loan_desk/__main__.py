"""CLI 入口：python -m loan_desk web / demo。"""
import json

import typer
import uvicorn

from loan_desk.adapters.db import init_db
from loan_desk.domain.desk import build_report, seed_state
from loan_desk.iface.config import PRODUCT

app = typer.Typer(help="Loan Desk：共享设备借还台")


@app.command()
def web(host: str = "127.0.0.1", port: int = 8000) -> None:
    """启动 Web 工作台。"""
    init_db()
    uvicorn.run("loan_desk.iface.web:app", host=host, port=port, reload=False)


@app.command()
def demo(json_out: bool = False) -> None:
    """用内置样例台单跑一次，输出真实计算报告。"""
    report = build_report(seed_state())
    if json_out:
        typer.echo(json.dumps(report, ensure_ascii=False, indent=2))
        return
    typer.echo(f"{PRODUCT['name']} · {report['site']} · {report['desk_date']}")
    typer.echo(report["summary"])
    typer.echo("\n## 设备")
    for asset in report["assets"]:
        typer.echo(f"{asset['code']} | {asset['name']} | {asset['status_label']} | 配件 {asset['kit_count']} 件")
    typer.echo("\n## 队列")
    for row in report["queue"]:
        typer.echo(f"{row['asset_code']} | {row['who']} | {row['start_label']}–{row['end_label']} | {row['waiting']}")
    typer.echo("\n## 异常")
    for conflict in report["conflicts"]:
        typer.echo(f"预约冲突：{conflict['asset_code']} · {conflict['left']['who']} / {conflict['right']['who']}")
    for item in report["missing"]:
        typer.echo(f"缺件待核对：{item['loan_id']} · {item['asset_name']} · {item['items']}")


if __name__ == "__main__":
    app()
