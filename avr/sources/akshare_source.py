"""AKShare 数据源（免费、不用注册）。https://github.com/akfamily/akshare

用到的接口（2026-12 实测可用）：
  股票池       中证指数官网成分股      index_stock_cons_csindex
  估值历史     百度股市通（约 10 年）   stock_zh_valuation_baidu / stock_hk_valuation_baidu
  日线行情     新浪（前复权）          stock_zh_a_hist_sina / stock_hk_hist_sina（≥1.20.46；旧版名
                                          stock_zh_a_daily / stock_hk_daily，price() 里 hasattr 双分派）
  A 股年报     东方财富               stock_cash_flow_sheet_by_yearly_em 等三张表
  港股年报     东方财富               stock_financial_hk_report_em
  行业         A 股巨潮（中证行业分类）、港股东方财富公司资料

AKShare 接口偶尔改名或改列名。哪个接口坏了，只要改本文件里对应的那个函数；
下面的 parse_* 函数只做格式转换，单元测试用 tests/fixtures/ 里的真实样本检查它们。
"""
from __future__ import annotations

import inspect
import os
import time
from datetime import date, timedelta
from typing import Any, Callable, Dict

import pandas as pd

from ..symbols import normalize
from .base import DataSource, NoData

VALUATION_INDICATOR = {"pb": "市净率", "pe_ttm": "市盈率(TTM)"}
ORG_TYPE_MAP = {"通用": "general", "银行": "bank", "保险": "insurance", "证券": "securities"}
# akshare 新版把港股三大报表的列名从英文改成中文；解析统一用英文，中文列名在这里改回去
HK_REPORT_COLUMNS = {"REPORT_DATE": "报告期", "STD_ITEM_NAME": "项目名称", "AMOUNT": "金额"}


def _patch_mini_racer_singleton() -> None:
    """py_mini_racer 单例化（2026-12-11，修 full run 崩溃；2026-12-12 r4 评审勘误根因）。

    akshare 的新浪日线 / 交易日历接口每次调用都新建 MiniRacer 实例。r4 评审实测
    勘误：崩溃触发=**多线程并发构造**（两个构造在 V8 初始化窗口内交叠的竞态——
    干净小进程 3 线程并发即 FATAL SIGTRAP，先吃 4 GiB 再单线程新建则正常），
    不是本注记初稿写的「350 只取数后内存水位高」。本仓 18:10 档线程池 workers=3、
    每只股票重复调用，「每次新建」=高概率并发构造。这里把 py_mini_racer.MiniRacer
    换成一个替身类：真实例在 import 本模块时（单线程、无并发窗口）就建好，akshare
    的每次「新建」都复用它。调用图内用 JS 的共三条路径——新浪日线两处（hk_js_decode）
    和 stock_industry_change_cninfo（cninfo.js/CryptoJS，r4 B-M4 补记），类层面替换
    后全部收敛到同一实例；akshare 对实例只有 eval + call，重复 eval 只会重复声明
    同一个函数，复用安全（cninfo 路径 200 轮并发实测无异样）。

    权衡注记（r4 B-M3）：补丁在 import 期就 import py_mini_racer，使它从「只有取数
    路径才需要」变成全 CLI 硬依赖（没装 akshare/py_mini_racer 时 check/track/demo
    也起不来，实测 exit 2）。不改回惰性：惰性=首个取数时才建实例=落进线程池并发
    窗口里构造=本案崩溃的真实触发；本项目 requirements 本就必装 akshare，硬依赖
    是可接受的代价。

    幂等护栏记在 py_mini_racer 模块属性上（r4 B-M1）：类身份比较在本模块重新执行
    （reload 等）时会因类对象新建而恒为 False，模块属性标记才能真的幂等。
    """
    import py_mini_racer

    if getattr(py_mini_racer, "_avr_singleton_patched", False):
        return  # 已打补丁，幂等（模块属性标记，模块重执行也认）
    py_mini_racer._avr_singleton_patched = True
    _SharedMiniRacer._real = py_mini_racer.MiniRacer()
    py_mini_racer.MiniRacer = _SharedMiniRacer


class _SharedMiniRacer:
    """转发到共享 MiniRacer 实例的替身。

    akshare 现行只用 eval/call；with 协议一并转发（r4 B-M2——Python 对 with 取的是
    类型上的 __enter__/__exit__，实例级 __getattr__ 接不到，不转发则 with 替身会
    TypeError）。isinstance(x, py_mini_racer.MiniRacer) 仍不认替身，现无消费方。
    """

    _real: Any = None

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)

    def __enter__(self) -> Any:
        return self._real.__enter__()

    def __exit__(self, *exc: Any) -> Any:
        return self._real.__exit__(*exc)


_patch_mini_racer_singleton()


def _ak():
    # AKShare 用 tqdm 打印进度条；多线程下会刷屏，统一关掉（tqdm 4.66+ 认这个环境变量）
    os.environ.setdefault("TQDM_DISABLE", "1")
    try:
        import akshare as ak  # 延迟导入：没装 akshare 也能跑演示模式
    except ImportError as exc:
        raise NoData("没有安装 akshare，请运行 pip install -r requirements.txt") from exc
    return ak


def _call(fn: Callable[..., Any], *args: Any, retries: int = 2, **kwargs: Any) -> Any:
    """调一次接口，失败重试。"""
    last: Exception = NoData("未知错误")
    for attempt in range(retries + 1):
        try:
            return fn(*args, **kwargs)
        except Exception as exc:  # 网络抖动、对方限流
            last = exc
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))
    raise last


# ---------------- 格式转换（纯函数，可单测） ----------------

def parse_csindex(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for code, name, exch in zip(df["成分券代码"], df["成分券名称"], df["交易所"]):
        code = str(code).strip()
        exch = str(exch)
        try:
            if "香港" in exch:
                sym = normalize(code.replace(".HK", "") + ".HK").symbol
            elif "上海" in exch:
                sym = normalize(f"{code.zfill(6)}.SH").symbol
            elif "深圳" in exch:
                sym = normalize(f"{code.zfill(6)}.SZ").symbol
            elif "北京" in exch:
                sym = normalize(f"{code.zfill(6)}.BJ").symbol
            else:
                continue  # 美股等其他交易所不在本项目范围
        except ValueError:
            continue
        rows.append({"symbol": sym, "name": str(name)})
    return pd.DataFrame(rows, columns=["symbol", "name"])


def parse_baidu(df: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame({"date": pd.to_datetime(df["date"], errors="coerce"),
                        "value": pd.to_numeric(df["value"], errors="coerce")})
    return out.dropna()


def parse_daily(df: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({
        "date": pd.to_datetime(df["date"], errors="coerce"),
        "open": pd.to_numeric(df["open"], errors="coerce"),
        "high": pd.to_numeric(df["high"], errors="coerce"),
        "low": pd.to_numeric(df["low"], errors="coerce"),
        "close": pd.to_numeric(df["close"], errors="coerce"),
    })


def _col(df: pd.DataFrame, name: str) -> pd.Series:
    if name in df.columns:
        return pd.to_numeric(df[name], errors="coerce")
    return pd.Series([float("nan")] * len(df), index=df.index)


def _by_year(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["_period_end"] = pd.to_datetime(df["REPORT_DATE"], errors="coerce")
    df["fiscal_year"] = df["_period_end"].dt.year
    df = df.dropna(subset=["fiscal_year"])
    df["fiscal_year"] = df["fiscal_year"].astype(int)
    return df.drop_duplicates("fiscal_year", keep="first").set_index("fiscal_year")


def parse_a_statements(cash: pd.DataFrame, profit: pd.DataFrame, balance: pd.DataFrame) -> pd.DataFrame:
    """A 股三张年报表 -> 数据约定的 financials 格式。"""
    c, p, b = _by_year(cash), _by_year(profit), _by_year(balance)
    years = sorted(set(c.index) | set(p.index) | set(b.index))
    out = pd.DataFrame(index=years)
    out.index.name = "fiscal_year"
    out["ocf"] = _col(c, "NETCASH_OPERATE").reindex(years)
    out["capex"] = _col(c, "CONSTRUCT_LONG_ASSET").abs().reindex(years)
    out["net_profit"] = _col(p, "PARENT_NETPROFIT").reindex(years)
    debt_cols = ["SHORT_LOAN", "LONG_LOAN", "BOND_PAYABLE", "NONCURRENT_LIAB_1YEAR"]
    # 有资产负债表的年份，借款科目为空表示没有借款，按 0；没有资产负债表的年份留空
    debt = pd.concat([_col(b, k) for k in debt_cols], axis=1).sum(axis=1, min_count=0) if len(b) else pd.Series(dtype=float)
    out["debt"] = debt.reindex(years)
    out["period_end"] = pd.concat([t["_period_end"] for t in (c, p, b) if len(t)], axis=1).max(axis=1).reindex(years) \
        if any(len(t) for t in (c, p, b)) else pd.NaT
    out["cash"] = _col(b, "MONETARYFUNDS").reindex(years)
    out["pretax_profit"] = _col(p, "TOTAL_PROFIT").reindex(years)
    # 利息支出为空表示没有利息（有利润表的年份按 0）
    out["interest_expense"] = _col(p, "FE_INTEREST_EXPENSE").fillna(0).reindex(years) if len(p) else float("nan")
    out["income_tax"] = _col(p, "INCOME_TAX").reindex(years)
    out["equity"] = _col(b, "TOTAL_EQUITY").reindex(years)
    notices = []
    for t in (c, p, b):
        if "NOTICE_DATE" in t.columns:
            notices.append(pd.to_datetime(t["NOTICE_DATE"], errors="coerce").reindex(years))
    out["available_date"] = pd.concat(notices, axis=1).max(axis=1) if notices else pd.NaT
    org = None
    for t in (c, p, b):
        if "ORG_TYPE" in t.columns and len(t):
            org = t["ORG_TYPE"].reindex(years)
            break
    out["statement_type"] = [ORG_TYPE_MAP.get(str(v), "unknown") for v in org] if org is not None else "unknown"
    return out.reset_index()


def _hk_items(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()
    d = df.rename(columns={cn: en for en, cn in HK_REPORT_COLUMNS.items()})
    d["_period_end"] = pd.to_datetime(d["REPORT_DATE"], errors="coerce")
    d = d.dropna(subset=["_period_end"])
    d["fiscal_year"] = d["_period_end"].dt.year.astype(int)
    d["AMOUNT"] = pd.to_numeric(d["AMOUNT"], errors="coerce")
    table = d.pivot_table(index="fiscal_year", columns="STD_ITEM_NAME", values="AMOUNT", aggfunc="first")
    table["_period_end"] = d.groupby("fiscal_year")["_period_end"].max()
    return table


def _sum_items(table: pd.DataFrame, names: list, years: list, absolute: bool = False,
               zero_if_absent: bool = False) -> pd.Series:
    """几个科目相加。zero_if_absent=True 时，表里有这一年但科目都没有，按 0（例如没有借款）。"""
    if table.empty:
        return pd.Series([float("nan")] * len(years), index=years)
    cols = [table[n] for n in names if n in table.columns]
    if not cols:
        base = pd.Series(0.0 if zero_if_absent else float("nan"), index=table.index)
        return base.reindex(years)
    s = pd.concat(cols, axis=1)
    if absolute:
        s = s.abs()
    return s.sum(axis=1, min_count=0 if zero_if_absent else 1).reindex(years)


def parse_hk_statements(cash: pd.DataFrame, profit: pd.DataFrame, balance: pd.DataFrame) -> pd.DataFrame:
    """港股三张年报表（东方财富长表格式）-> financials 格式。港股没有公告日，available_date 留空。"""
    c, p, b = _hk_items(cash), _hk_items(profit), _hk_items(balance)
    years = sorted(set(c.index) | set(p.index) | set(b.index))
    out = pd.DataFrame(index=years)
    out.index.name = "fiscal_year"
    out["ocf"] = _sum_items(c, ["经营业务现金净额"], years)
    out["capex"] = _sum_items(c, ["购建固定资产", "购建无形资产及其他资产"], years, absolute=True)
    out["net_profit"] = _sum_items(p, ["股东应占溢利"], years)
    # 有息负债：银行借款 + 非流动的应付票据（港股公司发行的票据、债券多记在这里）
    out["debt"] = _sum_items(b, ["短期贷款", "长期贷款", "应付票据(非流动)"], years, zero_if_absent=True)
    out["cash"] = _sum_items(b, ["现金及等价物", "短期存款"], years)
    out["pretax_profit"] = _sum_items(p, ["除税前溢利"], years)
    out["interest_expense"] = _sum_items(p, ["融资成本"], years, absolute=True, zero_if_absent=True)
    out["income_tax"] = _sum_items(p, ["税项"], years)
    # 银行、保险的报表没有「总权益」这一项，留空，ROIC 就不算
    out["equity"] = _sum_items(b, ["总权益"], years)
    ends = [t["_period_end"] for t in (c, p, b) if not t.empty]
    out["period_end"] = pd.concat(ends, axis=1).max(axis=1).reindex(years) if ends else pd.NaT
    out["available_date"] = pd.NaT
    out["statement_type"] = "unknown"
    return out.reset_index()


def parse_cninfo_industry(df: pd.DataFrame) -> str:
    """巨潮行业变更表 -> 一串行业名。优先用最新的中证行业分类。"""
    if df is None or df.empty:
        return ""
    d = df.copy()
    d["变更日期"] = pd.to_datetime(d.get("变更日期"), errors="coerce")
    pref = d[d["分类标准"].astype(str).str.startswith("中证行业分类标准") & ~d["分类标准"].astype(str).str.contains("旧")]
    pick = (pref if len(pref) else d).sort_values("变更日期").iloc[-1]
    parts = [pick.get(k) for k in ("行业门类", "行业次类", "行业大类", "行业中类")]
    seen = []
    for x in parts:
        if isinstance(x, str) and x and x not in seen:
            seen.append(x)
    return "/".join(seen)


# ---------------- 数据源 ----------------

def _hk_report(ak: Any, code: str, statement: str) -> pd.DataFrame:
    """取港股一张年报表。akshare 新旧两套参数名都认：
    旧版 stock_financial_hk_report_em(stock=代码, symbol=报表名, indicator="年度")，新版 (symbol=代码, indicator=报表名, period="年度")。"""
    fn = ak.stock_financial_hk_report_em
    if "stock" in inspect.signature(fn).parameters:
        return _call(fn, stock=code, symbol=statement, indicator="年度")
    return _call(fn, symbol=code, indicator=statement, period="年度")


class Source(DataSource):
    name = "akshare"

    def universe(self, index_code: str) -> pd.DataFrame:
        ak = _ak()
        return parse_csindex(_call(ak.index_stock_cons_csindex, symbol=str(index_code)))

    def valuation(self, symbol: str, metric: str) -> pd.DataFrame:
        ak = _ak()
        sec = normalize(symbol)
        ind = VALUATION_INDICATOR.get(metric)
        if ind is None:
            raise NoData(f"不支持的估值指标 {metric}")
        fn = ak.stock_hk_valuation_baidu if sec.market == "HK" else ak.stock_zh_valuation_baidu
        return parse_baidu(_call(fn, symbol=sec.code, indicator=ind, period="近十年"))

    def price(self, symbol: str) -> pd.DataFrame:
        ak = _ak()
        sec = normalize(symbol)
        if sec.market == "HK":
            # akshare 1.20.46 把新浪日线改名 *_hist_sina 且无别名；旧版回落旧名（两代调用形状一致）
            if hasattr(ak, "stock_hk_hist_sina"):
                df = _call(ak.stock_hk_hist_sina, symbol=sec.code, adjust="qfq")
            else:
                df = _call(ak.stock_hk_daily, symbol=sec.code, adjust="qfq")
        else:
            start = (date.today() - timedelta(days=365 * 11)).strftime("%Y%m%d")
            end = date.today().strftime("%Y%m%d")
            sym = f"{sec.exchange.lower()}{sec.code}"
            if hasattr(ak, "stock_zh_a_hist_sina"):
                df = _call(ak.stock_zh_a_hist_sina, symbol=sym,
                           start_date=start, end_date=end, adjust="qfq")
            else:
                df = _call(ak.stock_zh_a_daily, symbol=sym,
                           start_date=start, end_date=end, adjust="qfq")
        return parse_daily(df)

    def financials(self, symbol: str) -> pd.DataFrame:
        ak = _ak()
        sec = normalize(symbol)
        if sec.market == "HK":
            return parse_hk_statements(*[_hk_report(ak, sec.code, s) for s in ("现金流量表", "利润表", "资产负债表")])
        em = f"{sec.exchange}{sec.code}"
        cash = _call(ak.stock_cash_flow_sheet_by_yearly_em, symbol=em)
        profit = _call(ak.stock_profit_sheet_by_yearly_em, symbol=em)
        balance = _call(ak.stock_balance_sheet_by_yearly_em, symbol=em)
        return parse_a_statements(cash, profit, balance)

    def profile(self, symbol: str) -> Dict[str, Any]:
        ak = _ak()
        sec = normalize(symbol)
        if sec.market == "HK":
            df = _call(ak.stock_hk_company_profile_em, symbol=sec.code)
            if df is None or df.empty:
                raise NoData("没有公司资料")
            row = df.iloc[0]
            return {"name": str(row.get("公司名称", "")), "industry": str(row.get("所属行业", "") or "")}
        df = _call(ak.stock_industry_change_cninfo, symbol=sec.code,
                   start_date="19900101", end_date=date.today().strftime("%Y%m%d"))
        industry = parse_cninfo_industry(df)
        name = str(df["新证券简称"].iloc[-1]) if df is not None and len(df) and "新证券简称" in df.columns else ""
        return {"name": name, "industry": industry}
