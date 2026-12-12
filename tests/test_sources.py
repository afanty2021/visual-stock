from types import SimpleNamespace

import pandas as pd
import pytest

from avr.sources import Cache, FetchError, SourceChain, available_sources, load_source
from avr.sources import akshare_source as aks
from avr.sources.base import DataSource, NoData
from conftest import FIX


class Broken(DataSource):
    name = "broken"

    def valuation(self, symbol, metric):
        raise ConnectionError("网络断了")


class Empty(DataSource):
    name = "empty"

    def valuation(self, symbol, metric):
        return pd.DataFrame(columns=["date", "value"])


class Good(DataSource):
    name = "good"
    calls = 0

    def valuation(self, symbol, metric):
        Good.calls += 1
        return pd.DataFrame({"date": ["2024-01-02", "2024-01-01"], "value": ["1.5", "1.4"]})


class WrongShape(DataSource):
    name = "wrong"

    def valuation(self, symbol, metric):
        return pd.DataFrame({"day": ["2024-01-01"], "v": [1]})


def test_fallback_order_and_cleaning():
    chain = SourceChain([], sources=[Broken(), Empty(), WrongShape(), Good()])
    df = chain.get("valuation", "600000.SH", "pb")
    assert list(df["value"]) == [1.4, 1.5]          # 排序、转数字
    assert chain.used == {"good": 1}


def test_all_fail_message():
    chain = SourceChain([], sources=[Broken(), WrongShape()])
    with pytest.raises(FetchError) as e:
        chain.get("valuation", "600000.SH", "pb")
    assert "网络断了" in str(e.value) and "少了这些列" in str(e.value)


def test_unimplemented_capability_skipped():
    chain = SourceChain([], sources=[Good()])
    with pytest.raises(FetchError) as e:
        chain.get("price", "600000.SH")
    assert "没有任何数据源" in str(e.value)


def test_cache_roundtrip(tmp_path):
    Good.calls = 0
    cache = Cache(tmp_path, {"valuation": 1})
    c1 = SourceChain([], cache=cache, sources=[Good()])
    a = c1.get("valuation", "600000.SH", "pb")
    b = c1.get("valuation", "600000.SH", "pb")
    assert Good.calls == 1
    pd.testing.assert_frame_equal(a, b)
    assert str(b["date"].dtype).startswith("datetime64")


def test_registry_and_template():
    names = available_sources()
    assert {"akshare", "csv", "demo"} <= set(names)
    assert "TEMPLATE" not in names
    import importlib
    tpl = importlib.import_module("avr.sources.TEMPLATE")
    src = tpl.Source()
    with pytest.raises(NoData):
        src.valuation("600519", "pb")
    with pytest.raises(ValueError):
        load_source("nope")


def test_csv_source(tmp_path):
    (tmp_path / "valuation").mkdir()
    (tmp_path / "valuation" / "600519.SH_pb.csv").write_text("date,value\n2024-01-01,8.1\n2024-01-08,8.0\n", encoding="utf-8")
    (tmp_path / "profile.csv").write_text("symbol,name,industry\n600519,贵州茅台,白酒\n", encoding="utf-8")
    src = load_source("csv", root=tmp_path)
    chain = SourceChain([], sources=[src])
    assert len(chain.get("valuation", "600519", "pb")) == 2
    assert chain.get("profile", "600519.SH")["industry"] == "白酒"
    with pytest.raises(FetchError):
        chain.get("price", "600519.SH")


# ---------- AKShare 格式转换：用真实样本 ----------

def test_parse_csindex():
    a = aks.parse_csindex(pd.read_csv(FIX / "csindex_000300.csv", dtype=str))
    h = aks.parse_csindex(pd.read_csv(FIX / "csindex_930931.csv", dtype=str))
    assert a["symbol"].iloc[0] == "000001.SZ"
    assert h["symbol"].iloc[0] == "00001.HK"


def test_parse_a_statements():
    out = aks.parse_a_statements(pd.read_csv(FIX / "a_cashflow_000333.csv"), pd.read_csv(FIX / "a_profit_000333.csv"),
                                 pd.read_csv(FIX / "a_balance_000333.csv"))
    row = out[out["fiscal_year"] == 2025].iloc[0]
    assert row["ocf"] == pytest.approx(53345930000.0)
    assert row["capex"] == pytest.approx(11141889000.0)
    assert row["net_profit"] == pytest.approx(43945410000.0, rel=1e-3)
    assert row["debt"] == pytest.approx(43904550000 + 12658843000 + 3194774000 + 5821777000)
    assert row["cash"] == pytest.approx(85247150000.0)
    assert row["statement_type"] == "general"
    assert row["available_date"] == pd.Timestamp("2026-03-31")
    assert row["period_end"] == pd.Timestamp("2025-12-31")


def test_parse_hk_statements():
    out = aks.parse_hk_statements(pd.read_csv(FIX / "hk_cashflow_00700.csv"), pd.read_csv(FIX / "hk_profit_00700.csv"),
                                  pd.read_csv(FIX / "hk_balance_00700.csv"))
    row = out[out["fiscal_year"] == 2025].iloc[0]
    assert row["ocf"] == pytest.approx(303052000000)
    assert row["capex"] == pytest.approx(87482000000 + 25393000000)
    assert row["net_profit"] == pytest.approx(224842000000)
    assert row["debt"] == pytest.approx(42618000000 + 208369000000 + 126204000000)  # 借款 + 非流动应付票据
    assert row["period_end"] == pd.Timestamp("2025-12-31")
    assert row["cash"] == pytest.approx(141041000000 + 236801000000)
    assert pd.isna(row["available_date"])


def test_parse_misc():
    assert aks.parse_cninfo_industry(pd.read_csv(FIX / "cninfo_industry_000333.csv", dtype=str)).startswith("可选消费")
    pb = aks.parse_baidu(pd.read_csv(FIX / "baidu_pb_000333.csv"))
    assert len(pb) > 500 and pb["value"].notna().all()
    d = aks.parse_daily(pd.read_csv(FIX / "hk_daily_00700.csv"))
    assert list(d.columns) == ["date", "open", "high", "low", "close"]


def test_hk_financials_work_with_old_and_new_akshare(monkeypatch):
    # akshare 换过一次港股三大报表接口：参数名从 (stock, symbol, indicator) 改成 (symbol, indicator, period)，
    # 返回的列名从英文改成中文、还多带几列。两套都得取到同样的年报。
    tables = {"现金流量表": pd.read_csv(FIX / "hk_cashflow_00700.csv"),
              "利润表": pd.read_csv(FIX / "hk_profit_00700.csv"),
              "资产负债表": pd.read_csv(FIX / "hk_balance_00700.csv")}

    def old_akshare(stock, symbol, indicator):
        assert (stock, indicator) == ("00700", "年度")
        return tables[symbol]

    def new_akshare(symbol, indicator, period):
        assert (symbol, period) == ("00700", "年度")
        renamed = tables[indicator].rename(columns={"REPORT_DATE": "报告期", "STD_ITEM_NAME": "项目名称", "AMOUNT": "金额"})
        return renamed.assign(股票代码="00700", 项目代码="01", 标准报告期="2025-12-31 00:00:00")

    want = aks.parse_hk_statements(*(tables[s] for s in ("现金流量表", "利润表", "资产负债表")))
    for fn in (old_akshare, new_akshare):
        monkeypatch.setattr(aks, "_ak", lambda: SimpleNamespace(stock_financial_hk_report_em=fn))
        pd.testing.assert_frame_equal(aks.Source().financials("00700.HK"), want)


def test_price_daily_works_with_old_and_new_akshare(monkeypatch):
    # akshare 1.20.46 把新浪日线改名 *_hist_sina 且无别名（r4 B-I4）：新版走新名，旧版回落旧名，
    # 两代调用形状一致。不做双分派的后果：旧版用户的 AttributeError 被源链收成「取不到」，
    # 行情/回放/交易计划静默全空、daily 仍 exit 0 报「完成」。
    hk = pd.read_csv(FIX / "hk_daily_00700.csv")
    cn = pd.read_csv(FIX / "a_daily_000333.csv")
    calls = []

    def hk_new(**kw):
        assert kw == {"symbol": "00700", "adjust": "qfq"}
        calls.append("hk_new")
        return hk.copy()

    def hk_old(**kw):
        assert kw == {"symbol": "00700", "adjust": "qfq"}
        calls.append("hk_old")
        return hk.copy()

    def a_new(**kw):
        assert kw["symbol"] == "sz000333" and kw["adjust"] == "qfq" and kw["start_date"] and kw["end_date"]
        calls.append("a_new")
        return cn.copy()

    def a_old(**kw):
        assert kw["symbol"] == "sz000333" and kw["adjust"] == "qfq" and kw["start_date"] and kw["end_date"]
        calls.append("a_old")
        return cn.copy()

    monkeypatch.setattr(aks, "_ak", lambda: SimpleNamespace(stock_hk_hist_sina=hk_new, stock_zh_a_hist_sina=a_new))
    aks.Source().price("00700.HK")
    aks.Source().price("000333.SZ")
    assert calls == ["hk_new", "a_new"]

    calls.clear()
    monkeypatch.setattr(aks, "_ak", lambda: SimpleNamespace(stock_hk_daily=hk_old, stock_zh_a_daily=a_old))
    pd.testing.assert_frame_equal(aks.Source().price("00700.HK"), aks.parse_daily(hk))
    aks.Source().price("000333.SZ")
    assert calls == ["hk_old", "a_old"]


def test_parse_roic_inputs():
    a = aks.parse_a_statements(pd.read_csv(FIX / "a_cashflow_000333.csv"), pd.read_csv(FIX / "a_profit_000333.csv"),
                               pd.read_csv(FIX / "a_balance_000333.csv"))
    r = a[a["fiscal_year"] == 2025].iloc[0]
    assert r["pretax_profit"] == pytest.approx(53085343000.0)
    assert r["interest_expense"] == pytest.approx(2211331000.0)
    assert r["income_tax"] == pytest.approx(8565147000.0)
    assert r["equity"] == pytest.approx(236424223000.0)
    h = aks.parse_hk_statements(pd.read_csv(FIX / "hk_cashflow_00700.csv"), pd.read_csv(FIX / "hk_profit_00700.csv"),
                                pd.read_csv(FIX / "hk_balance_00700.csv"))
    r = h[h["fiscal_year"] == 2025].iloc[0]
    assert r["pretax_profit"] == pytest.approx(277249000000.0)
    assert r["interest_expense"] == pytest.approx(15130000000.0)
    assert r["income_tax"] == pytest.approx(47448000000.0)
    assert r["equity"] == pytest.approx(1241065000000.0)


def test_cache_drops_entries_from_old_schema(tmp_path):
    import json
    from avr.sources import Cache
    c = Cache(tmp_path, {"financials": 100})
    df = pd.DataFrame({"fiscal_year": [2024], "available_date": [None], "statement_type": ["general"], "ocf": [1.0],
                       "capex": [0.0], "net_profit": [1.0], "debt": [0.0], "cash": [0.0]})
    c.put("financials", "x", df, "akshare")
    assert c.get("financials", "x") is not None
    path = tmp_path / "financials" / "x.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload.pop("schema")  # 旧版本写的缓存没有 schema
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert c.get("financials", "x") is None


def test_clean_name():
    from avr.sources.base import clean_name
    assert clean_name("腾讯控股有限公司") == "腾讯控股"
    assert clean_name("万  科Ａ") == "万科A"
    assert clean_name("五 粮 液") == "五粮液"
    assert clean_name("美的集团") == "美的集团"


def test_financials_cache_kept_until_next_report_due(tmp_path):
    import json
    from avr.sources import Cache
    c = Cache(tmp_path, {"financials": 168})
    this_year = pd.Timestamp.now().year

    def fin(last_year):
        return pd.DataFrame({"fiscal_year": [last_year], "available_date": [None], "statement_type": ["general"], "ocf": [1.0],
                             "capex": [0.0], "net_profit": [1.0], "debt": [0.0], "cash": [0.0]})

    def age(key, days):
        path = tmp_path / "financials" / f"{key}.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["saved_at"] -= days * 86400
        path.write_text(json.dumps(payload), encoding="utf-8")

    # 去年的年报：下一份要到明年 4 月底才该出，存一年也还用缓存
    c.put("financials", "fresh", fin(this_year - 1), "akshare")
    age("fresh", 365)
    assert c.get("financials", "fresh") is not None
    # 三年前的年报：新的早该出了，超过 cache_hours 就重新下载
    c.put("financials", "late", fin(this_year - 3), "akshare")
    assert c.get("financials", "late") is not None
    age("late", 8)
    assert c.get("financials", "late") is None
