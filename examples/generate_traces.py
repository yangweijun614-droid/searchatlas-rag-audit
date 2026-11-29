"""生成 SearchAtlas RAG Audit 的合成中文制度问答轨迹集。

用法：python3 examples/generate_traces.py
输出：examples/chinese_rag_traces.json（200 条，含原有 6 条）

200 条按诊断场景分布（总量 200）：
- correct            40 条：预期条款全部召回且引用无误（含 10 条多轮改写后找齐）
- retrieval-miss     40 条：预期条款有 1 条未被任何一轮检索召回
- citation-omission  40 条：预期条款已召回，但答案漏引其中 1 条
- quote-mismatch     40 条：引用文字与检索原文不符（数字被改写）
- unseen-citation    20 条：引用指向从未被检索到的段落
- correct-abstention 20 条：知识库无相关条款，Agent 正确拒答

所有条款均为虚构制度，数字用固定种子随机抽取，可复现。
"""

import json
import random
from pathlib import Path

SEED = 20261129

AMOUNTS = [300, 500, 600, 800, 1000, 1500, 2000, 3000]
DAYS = [3, 5, 7, 10, 15, 30]
HOURS = [2, 4, 8]
MONTHS = [1, 3, 6, 12]
PERCENT = [50, 100, 150, 200]
PEOPLE = [3, 5, 10]

# (key, text模板, [问题1, 问题2], 检索词, 数字池)
# 每个模板恰好含一个 {n}，便于构造"引用数字被改写"的 mismatch 用例。
SPECS = [
    ("hotel-bj", "北京住宿按每人每晚不超过{n}元报销。", ["北京出差住宿限额是多少？", "北京住宿一晚最多能报多少？"], "北京 住宿 限额", AMOUNTS),
    ("hotel-sh", "上海住宿按每人每晚不超过{n}元报销。", ["上海出差住宿限额是多少？", "上海住宿一晚最多能报多少？"], "上海 住宿 限额", AMOUNTS),
    ("hotel-other", "其他城市住宿按每人每晚不超过{n}元报销。", ["去其他城市出差住宿限额是多少？", "非一线城市住宿能报多少？"], "其他城市 住宿 限额", AMOUNTS),
    ("flight-class", "飞行时间超过{n}小时可乘坐公务舱。", ["多长时间的航班可以坐公务舱？", "公务舱乘坐标准是什么？"], "航班 公务舱 标准", HOURS),
    ("train-class", "高铁行程超过{n}小时可乘坐一等座。", ["高铁坐一等座有什么条件？", "多久的高铁行程能坐一等座？"], "高铁 一等座 标准", HOURS),
    ("ticket-refund", "退票费超过{n}元须由部门负责人审批。", ["退票费由谁审批？", "退票费超过多少要审批？"], "退票费 审批", AMOUNTS),
    ("meal-allowance", "出差期间餐饮补贴为每人每天{n}元。", ["出差餐饮补贴一天多少钱？", "出差伙食补贴标准是多少？"], "出差 餐饮 补贴", AMOUNTS),
    ("meal-receipt", "餐饮发票须在消费后{n}日内提交。", ["餐饮发票多久内要提交？", "餐饮发票提交期限是几天？"], "餐饮 发票 提交期限", DAYS),
    ("taxi-note", "市内打车单次超过{n}元须备注事由。", ["打车多少钱以上要备注事由？", "市内打车报销有什么要求？"], "打车 报销 备注", AMOUNTS),
    ("taxi-deadline", "打车费用发生后{n}日内提交申请。", ["打车费最晚多久提交？", "打车报销申请期限是几天？"], "打车 报销 提交期限", DAYS),
    ("training-limit", "培训费每年最高报销{n}元。", ["培训费最多可以报销多少钱？", "一年培训费报销上限是多少？"], "培训费 额度", AMOUNTS),
    ("training-approval", "单次培训费超过{n}元须提前审批。", ["培训费超过多少要提前审批？", "培训费审批门槛是多少？"], "培训费 审批", AMOUNTS),
    ("leave-annual", "入职满一年可休年假{n}天。", ["入职满一年有几天年假？", "年假天数怎么算？"], "年假 天数", DAYS),
    ("leave-carry", "未休年假可顺延至次年{n}月。", ["年假没休完能顺延到什么时候？", "年假顺延截止到几月？"], "年假 顺延", MONTHS),
    ("leave-sick", "病假超过{n}天须提供医院证明。", ["病假超过几天要提供医院证明？", "请病假要医院证明吗？"], "病假 医院证明", DAYS),
    ("leave-sick-pay", "病假期间按基本工资的{n}%发放。", ["病假期间工资怎么发？", "病假工资发放比例是多少？"], "病假 工资", PERCENT),
    ("leave-personal", "事假每年累计不得超过{n}天。", ["事假一年最多能请几天？", "事假天数上限是多少？"], "事假 天数", DAYS),
    ("leave-marriage", "婚假为{n}天，须在领证后一年内休完。", ["婚假有几天？", "婚假要在什么时候休完？"], "婚假 天数", DAYS),
    ("leave-maternity", "产假为{n}天，包含法定节假日。", ["产假一共多少天？", "产假包含节假日吗？"], "产假 天数", DAYS),
    ("leave-paternity", "陪产假为{n}天。", ["陪产假有几天？", "陪产假天数是多少？"], "陪产假 天数", DAYS),
    ("overtime-pay", "工作日加班按小时工资的{n}%支付加班费。", ["工作日加班费怎么算？", "平时加班费发放比例是多少？"], "加班费 标准", PERCENT),
    ("overtime-leave", "加班满{n}小时可兑换一天调休。", ["加班多久能换一天调休？", "调休兑换标准是什么？"], "加班 调休", HOURS),
    ("attendance-late", "每月迟到累计超过{n}次扣发当月全勤奖。", ["迟到几次扣全勤奖？", "迟到多少次影响全勤奖？"], "迟到 全勤奖", PEOPLE),
    ("attendance-flex", "弹性工作制核心工作时间为{n}点至17点。", ["弹性工作制的核心工作时间是几点？", "弹性工作核心时段从几点开始？"], "弹性工作制 核心时间", [9, 10]),
    ("procurement-limit", "单次采购超过{n}元须走招标流程。", ["采购超过多少钱要招标？", "采购招标门槛是多少？"], "采购 招标 限额", AMOUNTS),
    ("procurement-approval", "采购申请须提前{n}个工作日提交审批。", ["采购申请要提前几天提交？", "采购审批提前多久申请？"], "采购 审批 提前", DAYS),
    ("contract-seal", "合同用印须提前{n}个工作日申请。", ["合同用印要提前几天申请？", "用印申请提前多久？"], "合同 用印 申请", DAYS),
    ("contract-review", "金额超过{n}元的合同须经法务审核。", ["多少金额以上的合同要法务审核？", "合同法务审核门槛是多少？"], "合同 法务 审核", AMOUNTS),
    ("it-laptop", "新员工入职后{n}个工作日内配发办公电脑。", ["新员工多久能领到办公电脑？", "入职后几天配发电脑？"], "入职 办公电脑 配发", DAYS),
    ("it-repair", "设备报修后{n}小时内响应。", ["设备报修多久有人响应？", "报修响应时限是多久？"], "设备 报修 响应", HOURS),
    ("infosec-password", "密码每{n}天须更换一次。", ["密码多久换一次？", "密码更换周期是几天？"], "密码 更换 周期", DAYS),
    ("infosec-export", "外发文件审批记录保留{n}个月。", ["外发文件审批记录保留多久？", "外发审批记录保存几个月？"], "外发文件 审批 记录", MONTHS),
    ("meeting-book", "会议室须提前{n}小时预订。", ["会议室要提前多久预订？", "会议室预订提前几小时？"], "会议室 预订", HOURS),
    ("meeting-cancel", "取消预订须提前{n}小时，否则计入爽约一次。", ["取消会议室预订要提前多久？", "会议室取消预订有什么规则？"], "会议室 取消 预订", HOURS),
    ("archive-keep", "员工档案须保存至离职后{n}年。", ["员工档案离职后保存几年？", "离职后档案保存年限是多少？"], "员工档案 保存年限", MONTHS),
    ("archive-access", "查阅本人档案须提前{n}个工作日预约。", ["查阅档案要提前几天预约？", "档案查阅预约提前多久？"], "档案 查阅 预约", DAYS),
    ("secret-keep", "涉密文件须在{n}日内归档。", ["涉密文件多久内要归档？", "涉密文件归档期限是几天？"], "涉密文件 归档", DAYS),
    ("secret-level", "绝密级文件传阅范围不得超过{n}人。", ["绝密文件最多能给几个人传阅？", "绝密文件传阅人数上限是多少？"], "绝密文件 传阅范围", PEOPLE),
    ("perf-review", "绩效评估每{n}个月进行一次。", ["绩效评估多久做一次？", "绩效评估周期是几个月？"], "绩效评估 周期", MONTHS),
    ("perf-appeal", "对绩效结果有异议须在{n}个工作日内申诉。", ["绩效申诉要在几天内提出？", "绩效结果异议申诉期限是多久？"], "绩效 申诉 期限", DAYS),
    ("expense-deadline", "费用发生后{n}日内须提交报销申请。", ["费用发生后多久内要报销？", "报销申请提交期限是几天？"], "报销 提交期限", DAYS),
    ("expense-audit", "报销单提交后{n}个工作日内完成审核。", ["报销单提交后几天能审完？", "报销审核时限是多久？"], "报销 审核 时限", DAYS),
    ("travel-approval", "出差须提前{n}个工作日提交审批。", ["出差要提前几天审批？", "出差审批提前多久申请？"], "出差 审批 提前", DAYS),
    ("travel-report", "出差返回后{n}个工作日内须提交出差报告。", ["出差回来几天内要交报告？", "出差报告提交期限是多久？"], "出差报告 提交期限", DAYS),
    ("allowance-comm", "通讯补贴为每月{n}元。", ["通讯补贴一个月多少钱？", "通讯补贴标准是多少？"], "通讯补贴 标准", AMOUNTS),
    ("allowance-transport", "交通补贴为每月{n}元。", ["交通补贴一个月多少钱？", "交通补贴标准是多少？"], "交通补贴 标准", AMOUNTS),
    ("allowance-housing", "住房补贴为每月{n}元。", ["住房补贴一个月多少钱？", "住房补贴标准是多少？"], "住房补贴 标准", AMOUNTS),
    ("onboard-doc", "新员工须在入职后{n}个工作日内提交齐全资料。", ["新员工入职后几天内要交齐资料？", "入职资料提交期限是多久？"], "入职 资料 提交", DAYS),
    ("onboard-trial", "试用期为{n}个月。", ["试用期是几个月？", "试用期时长是多少？"], "试用期 时长", MONTHS),
    ("offboard-notice", "正式员工离职须提前{n}天书面通知。", ["离职要提前几天通知？", "离职提前通知期限是几天？"], "离职 提前通知", DAYS),
    ("offboard-handover", "离职交接须在最后工作日前{n}个工作日完成。", ["离职交接要在什么时候完成？", "离职交接截止时间是？"], "离职 交接", DAYS),
    ("vendor-review", "供应商资质每年复核{n}次。", ["供应商资质多久复核一次？", "供应商资质每年复核几次？"], "供应商 资质 复核", PEOPLE),
    ("vendor-pay", "供应商款项在验收后{n}个工作日内支付。", ["供应商款项验收后几天支付？", "供应商付款账期是多久？"], "供应商 付款 账期", DAYS),
    ("legal-review", "对外协议须提前{n}个工作日送法务审核。", ["对外协议要提前几天送法务？", "对外协议法务审核提前多久？"], "对外协议 法务审核", DAYS),
    ("hiring-approval", "新增岗位须提前{n}个工作日提交编制申请。", ["新增岗位要提前几天申请编制？", "新增岗位编制申请提前多久？"], "新增岗位 编制 申请", DAYS),
    ("hiring-interview", "面试评价须在面试后{n}个工作日内提交。", ["面试评价要在几天内提交？", "面试评价提交期限是多久？"], "面试评价 提交期限", DAYS),
    ("travel-perdiem", "出差伙食补贴为每人每天{n}元。", ["出差伙食补贴一天多少钱？", "出差伙食补贴标准是多少？"], "出差 伙食补贴", AMOUNTS),
    ("travel-insurance", "出差须购买保额不低于{n}万元的旅行保险。", ["出差旅行保险保额最低多少？", "出差保险保额要求是多少？"], "出差 旅行保险 保额", [10, 20, 30, 50]),
    ("taxi-night", "夜间打车（23点后）单次超过{n}元须备注事由。", ["夜间打车多少钱以上要备注？", "23点后打车报销有什么要求？"], "夜间打车 报销", AMOUNTS),
    ("meal-client", "客户招待餐费人均不得超过{n}元。", ["招待客户餐费人均限额多少？", "客户招待餐费标准是多少？"], "客户招待 餐费 限额", AMOUNTS),
]

# 分布：新增 194 条（原有 6 条保留，correct/ miss / omission / mismatch 各补 39，
# unseen / abstention 各补 19，最终 correct 40、miss 40、omission 40、mismatch 40、
# unseen 20、abstention 20）
PLAN = [
    ("correct", 39),
    ("retrieval-miss", 39),
    ("citation-omission", 39),
    ("quote-mismatch", 39),
    ("unseen-citation", 19),
    ("correct-abstention", 19),
]
REWRITE_CORRECT = 10  # correct 里做成"首轮未找齐、改写后找齐"的多轮用例数


def pick_specs(rng, count):
    """抽 count 条不重复的条款。"""
    return rng.sample(SPECS, count)


def clause_text(spec, n):
    return spec[1].format(n=n)


def wrong_number(spec, n, rng):
    pool = [v for v in spec[4] if v != n]
    return rng.choice(pool)


def make_case(rng, seq, category, specs, rewrite=False):
    """按目标诊断场景构造一条轨迹。seq 为全局序号，用于生成唯一 ID。"""
    n = rng.choice(specs[0][4])
    text0 = clause_text(specs[0], n)
    q0 = rng.choice(specs[0][2])
    hit0 = f"{specs[0][0]}-{seq:03d}"
    expected = [hit0]
    queries = [{"id": "q1", "query": specs[0][3], "hits": [{"id": hit0, "text": text0}]}]
    citations = [{"id": hit0, "quote": text0, "query_id": "q1"}]
    answer = text0
    abstained = False

    if len(specs) > 1:
        n1 = rng.choice(specs[1][4])
        text1 = clause_text(specs[1], n1)
        q1 = rng.choice(specs[1][2])
        hit1 = f"{specs[1][0]}-{seq:03d}"
        expected.append(hit1)
        question = q0 + q1
    else:
        text1 = hit1 = q1 = None
        question = q0

    if category == "correct":
        if rewrite:
            # 首轮只召回第一条，改写查询后补查找齐第二条
            queries = [
                {"id": "initial", "query": specs[0][3], "hits": [{"id": hit0, "text": text0}]},
                {"id": "rewrite", "query": specs[1][3], "depends_on": ["initial"],
                 "hits": [{"id": hit1, "text": text1}]},
            ]
            citations = [
                {"id": hit0, "quote": text0, "query_id": "initial"},
                {"id": hit1, "quote": text1, "query_id": "rewrite"},
            ]
            answer = text0 + text1
        else:
            if len(specs) > 1:
                queries[0]["hits"].append({"id": hit1, "text": text1})
                citations.append({"id": hit1, "quote": text1, "query_id": "q1"})
                answer = text0 + text1
    elif category == "retrieval-miss":
        # 第二条预期条款没有任何一轮召回
        if rewrite:
            queries = [
                {"id": "initial", "query": specs[0][3], "hits": [{"id": hit0, "text": text0}]},
                {"id": "rewrite", "query": specs[1][3], "depends_on": ["initial"], "hits": []},
            ]
            citations = [{"id": hit0, "quote": text0, "query_id": "initial"}]
        answer = text0
    elif category == "citation-omission":
        # 两条都召回，只引用第一条
        queries[0]["hits"].append({"id": hit1, "text": text1})
        answer = text0
    elif category == "quote-mismatch":
        wrong = wrong_number(specs[0], n, rng)
        wrong_text = clause_text(specs[0], wrong)
        citations = [{"id": hit0, "quote": wrong_text, "query_id": "q1"}]
        answer = wrong_text
    elif category == "unseen-citation":
        fake_id = f"{specs[0][0]}-unseen-{seq:03d}"
        fake_text = clause_text(specs[0], rng.choice(specs[0][4]))
        queries = [{"id": "q1", "query": specs[0][3], "hits": []}]
        citations = [{"id": fake_id, "quote": fake_text}]
        answer = fake_text
        expected = []
    elif category == "correct-abstention":
        queries = [{"id": "q1", "query": specs[0][3], "hits": []}]
        citations = []
        answer = "当前知识库缺少相关条款。"
        expected = []
        abstained = True

    return {
        "case_id": f"{specs[0][0]}-{category}-{seq:03d}",
        "question": question,
        "queries": queries,
        "answer": answer,
        "citations": citations,
        "expected_ids": expected,
        "abstained": abstained,
    }


def main():
    rng = random.Random(SEED)
    root = Path(__file__).resolve().parent.parent
    existing = json.loads((root / "examples" / "chinese_rag_traces.json").read_text(encoding="utf-8"))
    cases = list(existing)
    seq = len(cases) + 1
    counts = {}
    for category, total in PLAN:
        for i in range(total):
            two = category in ("correct", "retrieval-miss", "citation-omission")
            specs = pick_specs(rng, 2 if two else 1)
            rewrite = category == "correct" and i < REWRITE_CORRECT
            if category == "retrieval-miss" and i % 4 == 3:
                rewrite = True  # 部分 miss 用例也走两轮，改写后仍未找齐
            cases.append(make_case(rng, seq, category, specs, rewrite=rewrite))
            counts[category] = counts.get(category, 0) + 1
            seq += 1
    assert len(cases) == 200, len(cases)
    assert len({c["case_id"] for c in cases}) == 200
    out = root / "examples" / "chinese_rag_traces.json"
    out.write_text(json.dumps(cases, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {len(cases)} cases to {out}")
    print("new cases by category:", counts)


if __name__ == "__main__":
    main()
