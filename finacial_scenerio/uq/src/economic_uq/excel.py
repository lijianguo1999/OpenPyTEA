"""Review export from the published SQLite tables, with source row keys."""
from pathlib import Path
import sqlite3, zipfile, re, math
from xml.sax.saxutils import escape
from openpyxl import load_workbook
from itertools import zip_longest
from openpyxl.utils import get_column_letter
from .importers import HOME


def tables(db):
    number = "0.000000"
    percent = "0.00%"
    count = "#,##0"

    def table(name, title, columns, sql, formats):
        rows = db.execute(sql).fetchall()
        headers = columns.split()
        sizes = [
            max(
                12,
                5
                + max(
                    sum(2 if ord(c) > 127 else 1 for c in str(v))
                    for v in [h, *col]
                    if v is not None and isinstance(v, str)
                ),
            )
            for h, col in zip(headers, zip(*rows))
        ]
        widths = [max(15 if f else 12, w) for w, f in zip(sizes, formats, strict=True)]
        return dict(
            name=name,
            title=title,
            headers=headers,
            widths=widths,
            formats=formats,
            rows=rows,
        )

    t = table(
        "概览",
        "2021 至 2024 年区域经济数据覆盖情况",
        "来源 矩阵 价格条数 混合赋值 仅用先验 未量化 维度待定 平均CV",
        """SELECT CASE source_type WHEN 'cn_power' THEN '中国工业电价' WHEN 'eu_power' THEN '欧洲工业电价'
       WHEN 'eu_gas' THEN '欧洲天然气' WHEN 'external' THEN '欧洲外部模型' WHEN 'national' THEN '中国全国报价代理'
       WHEN 'provincial' THEN '中国省级报价' WHEN 'imports' THEN '欧洲进口代理' ELSE '欧洲指数估算' END,
       matrix,count(*),sum(calibration_status='hybrid'),sum(calibration_status='prior'),sum(calibration_status='unquantified'),sum(unknown<>''),avg(cv)
       FROM prices GROUP BY source_type ORDER BY matrix,source_type""",
        [None, None] + [count] * 5 + [percent],
    )
    t["widths"][0] = 26
    yield t
    yield table(
        "价格分布",
        "边际价格分布与中央 90% 区间",
        "价格ID 地区 年份 物料 档位或规格 单位 基准价 P5 P50 P95 CV 赋值状态 基准口径 分布 均值 标准差 对数位置 对数标准差 GSD 地区ID 物料ID",
        """SELECT price_id,region,year,commodity,variant,currency||'/'||unit,value,p05,p50,p95,cv,calibration_status,baseline_statistic,distribution,mean,std,log_mu,log_sigma,gsd,region_id,commodity_id FROM prices ORDER BY price_id""",
        [None] * 6 + [number] * 4 + [percent] + [None] * 3 + [number] * 5 + [None] * 2,
    )
    yield table(
        "质量与来源",
        "系谱评分与原始单元格定位",
        "价格ID 矩阵 R C T G S B 未定维度 依据 工作簿 工作表 单元格",
        "SELECT price_id,matrix,R,C,T,G,S,B,unknown,reason,workbook,sheet,cell FROM prices ORDER BY price_id",
        [None] * 13,
    )
    yield table(
        "误差分项",
        "各分项对数标准差与共同来源",
        "价格ID 维度 方法 对数标准差 共享因子ID",
        "SELECT price_id,component,method,log_sigma,shared_factor_id FROM uncertainty_components ORDER BY price_id,component",
        [None, None, None, number, None],
    )
    yield table(
        "回测",
        "地区代理与电价遮蔽试验",
        "模型 样本 地区 采用 中位绝对百分误差 平均绝对百分误差 平均对数误差 对数RMSE",
        "SELECT model,n,areas,CASE used WHEN 1 THEN '是' ELSE '否' END,mdape,mape,log_bias,rmse_log FROM calibration_models ORDER BY model",
        [
            None,
            count,
            count,
            None,
            percent,
            percent,
            number,
            number,
        ],
    )


def encode_rows(tab, xml):
    """Expand the artifact-tool template while keeping memory independent of XML size."""
    styles = re.findall(r'<x:c r="[A-Z]+6" s="(\d+)"', xml)
    cols = [(get_column_letter(i), style) for i, style in enumerate(styles, 2)]
    for idx, row in enumerate(tab["rows"], 6):
        cells = []
        for (col, style), v in zip(cols, row, strict=True):
            if v is None or v == "":
                continue
            val = escape(v) if isinstance(v, str) else str(v)
            typ = "str" if isinstance(v, str) else "n"
            cells.append(f'<x:c r="{col}{idx}" s="{style}" t="{typ}"><x:v>{val}</x:v></x:c>')
        yield f'<x:row r="{idx}" ht="14" customHeight="1">{"".join(cells)}</x:row>'.encode()


def export(root):
    db = sqlite3.connect(root / "database/economic_scenarios.sqlite")
    try:
        payload = list(tables(db))
    finally:
        db.close()
    with zipfile.ZipFile(HOME / "config/review_template.zip") as z, zipfile.ZipFile(
        root / "database/economic_scenarios_uq.xlsx",
        "w",
        zipfile.ZIP_DEFLATED,
    ) as out:
        for name in z.namelist():
            data = z.read(name)
            match = re.fullmatch(r"xl/worksheets/sheet(\d+)\.xml", name)
            if not match:
                out.writestr(name, data)
                continue
            tab = payload[int(match[1]) - 1]
            xml = data.decode().replace('r="5" ht="20"', 'r="5" ht="14"')
            end = get_column_letter(len(tab["headers"]) + 1) + str(len(tab["rows"]) + 5)
            xml = re.sub(
                r"<x:dimension [^>]+/>",
                f'<x:dimension ref="B2:{end}"/>',
                xml,
            )
            before = xml.split('<x:row r="6"')[0]
            after = xml.split("</x:sheetData>")[1]
            with out.open(name, "w") as f:
                f.write(before.encode())
                for row in encode_rows(tab, xml):
                    f.write(row)
                f.write(b"</x:sheetData>")
                if tab["name"] != "概览":
                    f.write(f'<x:autoFilter ref="B5:{end}"/>'.encode())
                f.write(after.encode())


def verify(root):
    b = load_workbook(
        root / "database/economic_scenarios_uq.xlsx",
        read_only=True,
        data_only=False,
    )
    db = sqlite3.connect(root / "database/economic_scenarios.sqlite")
    try:
        for tab in tables(db):
            sheet = b[tab["name"]]
            it = sheet.iter_rows(
                min_row=5,
                min_col=2,
                max_col=len(tab["headers"]) + 1,
                values_only=True,
            )
            if list(next(it)) != tab["headers"]:
                raise ValueError(sheet.title)
            for i, (row, ref) in enumerate(zip_longest(it, tab["rows"]), 6):
                if row is None or ref is None:
                    raise ValueError((sheet.title, i))
                for a, e in zip(row, ref, strict=True):
                    if (
                        a == e
                        or (a is None and e == "")
                        or (isinstance(e, float) and math.isclose(a, e, rel_tol=1e-13))
                    ):
                        continue
                    raise ValueError((sheet.title, i, a, e))
    finally:
        db.close()
        b.close()
