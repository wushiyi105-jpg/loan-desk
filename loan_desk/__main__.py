"""CLI 入口：python -m loan_desk web / demo。"""
import json

import typer
import uvicorn

from loan_desk.adapters.db import init_db
from loan_desk.app.service import execute
from loan_desk.iface.config import PRODUCT

app = typer.Typer(help="Loan Desk：采购借还台")


@app.command()
def web(host: str = "127.0.0.1", port: int = 8000) -> None:
    """启动 Web 工作台。"""
    init_db()
    uvicorn.run("loan_desk.iface.web:app", host=host, port=port, reload=False)


@app.command()
def demo(json_out: bool = False) -> None:
    """用内置样例跑一次，输出结果。"""
    data = execute(PRODUCT["sample"])
    if json_out:
        typer.echo(json.dumps(data["result"], ensure_ascii=False, indent=2))
        return
    typer.echo(data["result"]["summary"])
    for section in data["result"]["sections"]:
        typer.echo(f"\n## {section['heading']}")
        if section.get("type") == "table":
            for row in section["rows"]:
                typer.echo(" | ".join(str(v) for v in row))
        elif section.get("type") == "list":
            for item in section["items"]:
                typer.echo(f"- {item}")


if __name__ == "__main__":
    app()
