"""Deterministic generator for 3-month synthetic bill fixtures and golden truth assertions.

Usage:
    uv run python tests/generate_fixtures.py          # Generate/overwrite tests/fixtures/
    uv run python tests/generate_fixtures.py --check  # Verify existing fixtures match identically
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
import tempfile
from pathlib import Path

import openpyxl
import pyzipper

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
ZIP_PASSWORD = b"123456"

FX_RATES = {
    "USD": {"2026-08": "7.15", "2026-09": "7.12", "2026-10": "7.10", "default": "7.15"},
    "JPY": {"2026-08": "0.048", "2026-09": "0.049", "2026-10": "0.048", "default": "0.048"},
}


def _build_wechat_xlsx(target_path: Path) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "微信支付账单"

    preamble = [
        ["微信支付账单明细"],
        ["昵称：[合成测试用户]"],
        ["起始时间：[2026-08-01 00:00:00] 终止时间：[2026-10-31 23:59:59]"],
        ["导出类型：[全部]"],
        ["导出时间：[2026-11-01 10:00:00]"],
        [""],
        ["共16笔记录"],
        ["收入：3笔 429.00元"],
        ["支出：13笔 6623.50元"],
        ["中性交易：0笔 0.00元"],
        ["注：本文件为全合成测试账单，不包含任何真实个人财务数据"],
        [""],
        [""],
        [""],
        [""],
        ["----------------------微信支付账单明细列表--------------------"],
    ]
    for row in preamble:
        ws.append(row)

    headers = [
        "交易时间",
        "交易类型",
        "交易对方",
        "商品",
        "收/支",
        "金额(元)",
        "支付方式",
        "当前状态",
        "交易单号",
        "商户单号",
        "备注",
    ]
    ws.append(headers)

    rows = [
        ["2026-08-05 12:10:00", "商户消费", "老乡鸡", "午餐套餐", "支出", "¥36.00", "零钱", "支付成功", "WX20260805001\t", "M0805001\t", "/"],
        ["2026-08-15 08:00:00", "商户消费", "网易云音乐", "黑胶VIP连续包月", "支出", "¥15.00", "零钱", "支付成功", "WX20260815001\t", "M0815001\t", "自动续费"],
        ["2026-08-20 19:00:00", "零钱通转入", "零钱通", "零钱通转入", "支出", "¥2000.00", "零钱", "已存入零钱通", "WX20260820001\t", "M0820001\t", "/"],
        ["2026-09-04 18:20:00", "商户消费", "麦当劳", "晚餐", "支出", "¥42.50", "零钱", "支付成功", "WX20260904001\t", "M0904001\t", "/"],
        ["2026-09-15 08:00:00", "商户消费", "网易云音乐", "黑胶VIP连续包月", "支出", "¥15.00", "零钱", "支付成功", "WX20260915001\t", "M0915001\t", "自动续费"],
        ["2026-09-22 10:00:00", "信用卡还款", "招商银行信用卡", "信用卡还款", "支出", "¥3500.00", "零钱", "已转账", "WX20260922001\t", "M0922001\t", "/"],
        ["2026-10-01 11:00:00", "商户消费", "滴滴出行", "快车行程", "支出", "¥59.00", "零钱", "交易关闭", "WX20261001001\t", "M1001001\t", "/"],
        ["2026-10-03 14:15:00", "商户消费", "优衣库", "秋季卫衣", "支出", "¥199.00", "零钱", "已全额退款", "WX20261003001\t", "M1003001\t", "/"],
        ["2026-10-03 16:30:00", "退款", "优衣库", "退款-秋季卫衣", "收入", "¥199.00", "零钱", "已存入零钱", "WX20261003002\t", "M1003001\t", "关联原单WX20261003001"],
        ["2026-10-05 09:12:00", "商户消费", "瑞幸咖啡", "生椰拿铁", "支出", "¥32.00", "招商银行信用卡(4321)", "支付成功", "WX20261005001\t", "M1005001\t", "/"],
        ["2026-10-06 10:00:00", "商户消费", "京东自营", "蓝牙耳机配件", "支出", "¥200.00", "零钱", "已退款(￥80.00)", "WX20261006002\t", "M1006002\t", "/"],
        ["2026-10-07 09:30:00", "退款", "京东自营", "部分退款-蓝牙耳机配件", "收入", "¥80.00", "零钱", "已存入零钱", "WX20261007001\t", "M1006002\t", "关联原单WX20261006002"],
        ["2026-10-09 14:20:00", "商户消费", "山姆会员商店", "日用品采购", "支出", "¥218.00", "招商银行信用卡(4321)", "支付成功", "WX20261009001\t", "M1009001\t", "/"],
        ["2026-10-12 19:30:00", "商户消费", "海底捞火锅", "门店聚餐消费", "支出", "¥300.00", "零钱", "支付成功", "WX20261012001\t", "M1012001\t", "/"],
        ["2026-10-12 22:15:00", "转账", "林小北", "微信转账", "收入", "¥150.00", "零钱", "已收款", "WX20261012002\t", "M1012002\t", "聚餐AA"],
        ["2026-10-15 08:00:00", "商户消费", "网易云音乐", "黑胶VIP连续包月", "支出", "¥15.00", "零钱", "支付成功", "WX20261015001\t", "M1015001\t", "自动续费"],
    ]
    for row in rows:
        ws.append(row)

    wb.save(target_path)


def _build_wechat_protected_zip(target_path: Path) -> None:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    preamble = [
        ["微信支付账单明细"],
        ["昵称：[合成测试用户]"],
        ["起始时间：[2026-10-01 00:00:00] 终止时间：[2026-10-20 23:59:59]"],
        ["导出类型：[全部]"],
        ["导出时间：[2026-10-21 09:00:00]"],
        [],
        ["共3笔记录"],
        ["收入：0笔 0.00元"],
        ["支出：3笔 85.00元"],
        ["中性交易：0笔 0.00元"],
        ["注：加密压缩包重叠区间测试样本"],
        [],
        [],
        [],
        [],
        ["----------------------微信支付账单明细列表--------------------"],
    ]
    for row in preamble:
        writer.writerow(row)

    writer.writerow(
        ["交易时间", "交易类型", "交易对方", "商品", "收/支", "金额(元)", "支付方式", "当前状态", "交易单号", "商户单号", "备注"]
    )
    writer.writerow(
        ["2026-10-05 09:12:00", "商户消费", "瑞幸咖啡", "生椰拿铁", "支出", "¥32.00", "招商银行信用卡(4321)", "支付成功", "WX20261005001\t", "M1005001\t", "/"]
    )
    writer.writerow(
        ["2026-10-15 08:00:00", "商户消费", "网易云音乐", "黑胶VIP连续包月", "支出", "¥15.00", "零钱", "支付成功", "WX20261015001\t", "M1015001\t", "自动续费"]
    )
    writer.writerow(
        ["2026-10-18 15:10:00", "商户消费", "星巴克", "美式咖啡", "支出", "¥38.00", "零钱", "支付成功", "WX20261018001\t", "M1018001\t", "/"]
    )

    csv_bytes = buf.getvalue().encode("utf-8-sig")
    with pyzipper.AESZipFile(
        target_path,
        "w",
        compression=pyzipper.ZIP_DEFLATED,
        encryption=pyzipper.WZ_AES,
    ) as zf:
        zf.setpassword(ZIP_PASSWORD)
        zf.writestr("微信支付账单(20261001-20261020).csv", csv_bytes)


def _build_alipay_csv(target_path: Path) -> None:
    lines: list[str] = [
        "------------------------------------------------------------------------------------",
        "支付宝交易明细",
        "账号:[synthetic@example.test]",
        "起始日期:[2026-08-01 00:00:00]    终止日期:[2026-10-31 23:59:59]",
        "------------------------------------------------------------------------------------",
        "交易记录明细列表",
        "共13笔记录",
        "注意：本文件使用GB18030编码并故意夹带尾部空格与制表符，用于测试脏格式清洗",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "----------------------------------交易明细------------------------------------------",
    ]

    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(
        [
            "交易时间",
            "交易分类",
            "交易对方",
            "对方账号",
            "商品说明",
            "收/支",
            "金额",
            "收/付款方式",
            "交易状态",
            "交易订单号",
            "商家订单号",
            "备注",
        ]
    )

    rows = [
        ["2026-08-10 09:00:00", "日用百货", "百度网盘  ", "bd@baidu.com", "百度网盘超级会员连续包月", "支出", "25.00 ", "余额宝", "交易成功 ", "AP20260810001\t", "AM0810001\t", "自动续费"],
        ["2026-08-18 12:30:00", "餐饮美食", "大米先生", "dm@alipay.com", "工作餐", "支出", "28.00", "花呗", "交易成功", "AP20260818001\t", "AM0818001\t", ""],
        ["2026-09-10 09:00:00", "日用百货", "百度网盘", "bd@baidu.com", "百度网盘超级会员连续包月", "支出", "25.00", "余额宝", "交易成功", "AP20260910001\t", "AM0910001\t", "自动续费"],
        ["2026-09-12 20:00:00", "信用借还", "蚂蚁花呗", "huabei@alipay.com", "花呗主动还款", "支出", "1200.00", "招商银行储蓄卡(8899)", "还款成功", "AP20260912001\t", "AM0912001\t", ""],
        ["2026-09-25 08:30:00", "交通出行", "深圳通乘车码", "szt@alipay.com", "地铁乘车先乘后付", "支出", "6.00", "余额宝", "交易成功", "AP20260925001\t", "AM0925001\t", "延迟扣款"],
        ["2026-10-02 10:00:00", "会员服务", "淘宝88VIP", "88vip@taobao.com", "淘宝88VIP年卡续费", "支出", "88.00", "余额宝", "交易成功", "AP20261002001\t", "AM1002001\t", "自动续费"],
        ["2026-10-03 08:10:00", "交通出行", "地铁乘车码", "metro@alipay.com", "地铁乘车码签约授权", "不计收支", "0.00", "花呗", "签约成功", "AP20261003001\t", "AM1003001\t", ""],
        ["2026-10-04 21:00:00", "数码电器", "淘宝-极客配件店", "shop@taobao.com", "Type-C扩展坞套装", "支出", "150.00", "花呗", "交易成功", "AP20261004001\t", "AM1004001\t", ""],
        ["2026-10-06 11:20:00", "退款", "淘宝-极客配件店", "shop@taobao.com", "退款-Type-C扩展坞套装", "收入", "50.00", "花呗", "退款成功", "AP20261006001\t", "AM1004001_REFUND\t", "关联订单AP20261004001"],
        ["2026-10-08 18:40:00", "生鲜超市", "盒马鲜生", "hema@alipay.com", "生鲜蔬果", "支出", "128.50", "招商银行信用卡(4321)", "交易成功", "AP20261008001\t", "AM1008001\t", ""],
        ["2026-10-10 09:00:00", "日用百货", "百度网盘", "bd@baidu.com", "百度网盘超级会员连续包月", "支出", "25.00", "余额宝", "交易成功", "AP20261010001\t", "AM1010001\t", "自动续费"],
        ["2026-10-14 08:45:00", "交通出行", "深圳通乘车码", "szt@alipay.com", "深圳地铁合并扣款", "支出", "8.00", "余额宝", "交易成功", "AP20261014001\t", "AM1014001\t", "延迟扣款"],
        ["2026-10-16 07:50:00", "交通出行", "Apple Pay交通卡", "transit@alipay.com", "NFC交通卡充值", "支出", "100.00", "余额宝", "交易成功", "AP20261016001\t", "AM1016001\t", ""],
    ]
    for row in rows:
        writer.writerow([f"{cell} " if idx % 3 == 0 else cell for idx, cell in enumerate(row)])

    footer = [
        "------------------------------------------------------------------------------------",
        "已导出共13笔交易",
        "导出时间：2026-11-01 10:05:00",
    ]
    content = "\n".join(lines) + "\n" + buf.getvalue() + "\n".join(footer) + "\n"
    target_path.write_bytes(content.encode("gb18030"))


def _build_cmb_credit_csv(target_path: Path) -> None:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(["交易日", "记账日", "交易摘要", "卡号末四位", "交易币种", "交易金额", "记账币种", "记账金额"])
    rows = [
        ["2026-10-05", "2026-10-06", "财付通-瑞幸咖啡", "4321", "CNY", "32.00", "CNY", "32.00"],
        ["2026-10-08", "2026-10-09", "支付宝-盒马鲜生", "4321", "CNY", "128.50", "CNY", "128.50"],
        ["2026-10-09", "2026-10-10", "财付通-山姆会员", "4321", "CNY", "216.50", "CNY", "216.50"],
        ["2026-10-11", "2026-10-12", "MUJI无印良品", "4321", "CNY", "165.00", "CNY", "165.00"],
        ["2026-10-13", "2026-10-14", "APP STORE TOKYO", "4321", "JPY", "1500", "CNY", "71.20"],
    ]
    for row in rows:
        writer.writerow(row)
    target_path.write_bytes(buf.getvalue().encode("utf-8-sig"))


def _build_overseas_card_csv(target_path: Path) -> None:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(["Transaction Date", "Post Date", "Description", "Currency", "Amount"])
    rows = [
        ["2026-08-03", "2026-08-04", "OPENAI *CHATGPT SUBSCR", "USD", "20.00"],
        ["2026-08-07", "2026-08-08", "ANTHROPIC CLAUDE.AI", "USD", "20.00"],
        ["2026-08-11", "2026-08-12", "ACME DEVCLOUD *9921", "USD", "15.00"],
        ["2026-08-20", "2026-08-21", "SPOTIFY USA", "USD", "10.00"],
        ["2026-09-03", "2026-09-04", "OPENAI *CHATGPT SUBSCR", "USD", "20.00"],
        ["2026-09-07", "2026-09-08", "ANTHROPIC CLAUDE.AI", "USD", "20.00"],
        ["2026-09-11", "2026-09-12", "ACME DEVCLOUD *4410", "USD", "15.20"],
        ["2026-09-20", "2026-09-21", "SPOTIFY USA", "USD", "10.00"],
        ["2026-10-03", "2026-10-04", "OPENAI *CHATGPT SUBSCR", "USD", "20.00"],
        ["2026-10-07", "2026-10-08", "ANTHROPIC CLAUDE.AI", "USD", "20.00"],
        ["2026-10-11", "2026-10-12", "ACME DEVCLOUD *7732", "USD", "15.40"],
        ["2026-10-14", "2026-10-15", "CURSOR, AI POWERED IDE", "USD", "20.00"],
        ["2026-10-20", "2026-10-21", "SPOTIFY USA", "USD", "12.50"],
    ]
    for row in rows:
        writer.writerow(row)
    target_path.write_bytes(buf.getvalue().encode("utf-8"))


def _build_golden_truth() -> dict:
    return {
        "schema_version": 1,
        "zip_password": ZIP_PASSWORD.decode("ascii"),
        "fx_rates_reference": FX_RATES,
        "files": [
            "wechat_2026_08_10.xlsx",
            "wechat_protected_2026_10.zip",
            "alipay_2026_08_10.csv",
            "cmb_credit_2026_08_10.csv",
            "overseas_card_2026_08_10.csv",
        ],
        "counts": {
            "total_parsed_rows": 50,
            "unique_raw_transactions": 48,
            "skipped_fingerprint_dups_from_zip": 2,
            "excluded_invalid_count": 2,
            "excluded_internal_count": 3,
            "auto_cross_channel_dup_count": 2,
            "auto_cross_channel_dup_cents": 16050,
            "refund_rows_matched_count": 3,
            "initial_pending_review_count": 2,
        },
        "pending_review_types": {
            "aa_offset": {
                "count": 1,
                "offset_cny_cents": 15000,
                "primary_merchant": "海底捞火锅",
                "secondary_merchant": "林小北",
            },
            "cross_channel_dup": {
                "count": 1,
                "primary_merchant": "山姆会员商店",
                "secondary_merchant": "财付通-山姆会员",
                "secondary_cny_cents": 21650,
            },
        },
        "monthly_net_expense_cents": {
            "initial": {
                "2026-08": 56875,
                "2026-09": 55272,
                "2026-10": 224929,
                "total": 337076,
            },
            "after_confirm_aa": {
                "2026-10": 209929,
                "total": 322076,
            },
            "after_confirm_aa_and_promo_dup": {
                "2026-10": 188279,
                "total": 300426,
            },
            "after_confirm_all_and_exclude_prepaid_transit": {
                "2026-10": 178279,
                "total": 290426,
            },
        },
        "expected_subscriptions": {
            "count": 8,
            "required_items": [
                {"norm_merchant_contains": "OPENAI", "charge_count": 3, "billing_cycle": "monthly", "detection_source": "both"},
                {"norm_merchant_contains": "ANTHROPIC", "charge_count": 3, "billing_cycle": "monthly", "detection_source": "both"},
                {"norm_merchant_contains": "CURSOR", "charge_count": 1, "detection_source": "lexicon"},
                {"norm_merchant_contains": "ACME DEVCLOUD", "charge_count": 3, "billing_cycle": "monthly", "detection_source": "cadence"},
                {"norm_merchant_contains": "SPOTIFY", "charge_count": 3, "billing_cycle": "monthly", "min_price_hike_pct": 20.0},
                {"norm_merchant_contains": "88VIP", "charge_count": 1, "detection_source": "lexicon"},
                {"norm_merchant_contains": "百度网盘", "charge_count": 3, "billing_cycle": "monthly", "detection_source": "both"},
                {"norm_merchant_contains": "网易云音乐", "charge_count": 3, "billing_cycle": "monthly", "detection_source": "both"},
            ],
        },
    }


def generate_all(output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    _build_wechat_xlsx(output_dir / "wechat_2026_08_10.xlsx")
    _build_wechat_protected_zip(output_dir / "wechat_protected_2026_10.zip")
    _build_alipay_csv(output_dir / "alipay_2026_08_10.csv")
    _build_cmb_credit_csv(output_dir / "cmb_credit_2026_08_10.csv")
    _build_overseas_card_csv(output_dir / "overseas_card_2026_08_10.csv")
    golden = _build_golden_truth()
    (output_dir / "golden_truth.json").write_text(
        json.dumps(golden, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _compare_xlsx_logical(path_a: Path, path_b: Path) -> bool:
    wb_a = openpyxl.load_workbook(path_a, data_only=True)
    wb_b = openpyxl.load_workbook(path_b, data_only=True)
    if wb_a.sheetnames != wb_b.sheetnames:
        return False
    for name in wb_a.sheetnames:
        rows_a = list(wb_a[name].iter_rows(values_only=True))
        rows_b = list(wb_b[name].iter_rows(values_only=True))
        if rows_a != rows_b:
            return False
    return True


def _compare_zip_logical(path_a: Path, path_b: Path) -> bool:
    with pyzipper.AESZipFile(path_a, "r") as za, pyzipper.AESZipFile(path_b, "r") as zb:
        za.setpassword(ZIP_PASSWORD)
        zb.setpassword(ZIP_PASSWORD)
        if za.namelist() != zb.namelist():
            return False
        for name in za.namelist():
            if za.read(name) != zb.read(name):
                return False
    return True


def check_all(fixtures_dir: Path) -> bool:
    if not fixtures_dir.exists():
        return False
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        generate_all(tmp_dir)
        expected_names = [
            "wechat_2026_08_10.xlsx",
            "wechat_protected_2026_10.zip",
            "alipay_2026_08_10.csv",
            "cmb_credit_2026_08_10.csv",
            "overseas_card_2026_08_10.csv",
            "golden_truth.json",
        ]
        for name in expected_names:
            existing = fixtures_dir / name
            fresh = tmp_dir / name
            if not existing.exists():
                print(f"MISSING fixture: {existing}", file=sys.stderr)
                return False
            if name.endswith(".xlsx"):
                ok = _compare_xlsx_logical(existing, fresh)
            elif name.endswith(".zip"):
                ok = _compare_zip_logical(existing, fresh)
            else:
                ok = existing.read_bytes() == fresh.read_bytes()
            if not ok:
                print(f"MISMATCH fixture: {existing}", file=sys.stderr)
                return False
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate or check deterministic synthetic fixtures.")
    parser.add_argument("--check", action="store_true", help="Verify fixtures match deterministic generator.")
    args = parser.parse_args()

    if args.check:
        ok = check_all(FIXTURES_DIR)
        if ok:
            print("All synthetic fixtures and golden_truth.json match deterministically.")
            return 0
        return 1

    generate_all(FIXTURES_DIR)
    print(f"Generated synthetic fixtures in {FIXTURES_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
