#!/usr/bin/env python3
"""Zero-latency (0.08s) mechanical gate v3.3 for Jimeng HappyWan & Seedance prompt packages.

Checks every ```text ... ``` prompt block in a markdown handoff file for:
1. Exact match between declared `本段 --ref` placeholders and placeholders used inside the prompt block
   (supports `##` and fallback `###`, optional backticks, warns when missing on active segments);
2. Model-aware `--ref` limits:
   - `happywan` (`dreamina_happywan` m2v): <= 50 images, <= 10 videos, <= 10 audios, <= 70 total;
   - `seedance` (`seedance_2.5_flash` m2v): conservative <= 7 total (prevents canvas draft save `error.code=2`);
3. HappyWan single-act `<= 25s` voice-timbre stability hard gate (scans title + metadata body, warns if missing);
4. Accidental double quotes (which cause giant white title text on screen), unless --allow-short-glyphs;
5. Visual & AUDIO Pink-Elephant trigger roots (10 concise roots: 打击乐/鼓点/底鼓/钢琴/拨弦/弦乐/乐器/伴奏/配乐/电子提示音)
   without false-blocking legitimate `无背景音乐` / `零背景音乐`;
6. Battle-tested ruinous scene/action/TTS/copyright triggers;
7. Flat narrator / broadcast voice-tone killers (`沉稳磁性`, `冷静专业`, `稳健播报`, etc.);
8. Bracketed pinyin annotations (e.g. `（tún）`) that cause TTS syllable stuttering/repetition;
9. Looking directly into camera (`直视镜头` / `面向镜头`) in non-final segments (including single-act HW01/HW01A tests);
10. Spoken `{...}` block hygiene: non-empty, overall speed guard (`3.5–6.0 字/s`), multi-turn speed guard,
    single-block overload (`> 45 chars` causing opening stutter/A-V drift);
11. Semantic brand-safety isolation guard: parses asset descriptions from tables/lists/`--ref` parentheticals so
    unbranded produce / empty scenes / whiteboards / plaques at `@图片5+` are NOT false-blocked, while branded packs
    at `@图片3~4` ARE caught; falls back to `@图片>=5` only when no asset descriptions exist;
12. Non-blocking WARN checks: 11-day verified slip-pronunciation lexicon & 3–5 letter UPPERCASE acronyms
    inside `{...}` + single-act prompt body overload (`> 3100` non-whitespace chars).
"""
import argparse
import pathlib
import re
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

PINK_ELEPHANT_WORDS = [
    "对称走廊",
    "锅炉",
    "铁皮",
    "乌云",
    "废墟",
    "挂历",
    "双胞胎",
    "五胞胎",
    "无商标",
    "无标",
    "暗黑房间",
    "无字",
    "字母符号",
    "蚀刻",
]

RUINOUS_TRIGGERS = [
    ("鱼眼", "易出圆形猫眼门镜黑圈 → 改写『近距离夸张广角特写、全画幅边缘干净通透』"),
    ("霓虹", "日景写霓虹会把窗外变黑夜圆月 → 改写『明亮暖红/金绿发光立体图案』"),
    ("光幕向两侧", "会把『幕』画成舞台大黄布窗帘 → 改用『浓白蒸汽雾幕/雪白粉雾向四周散开』"),
    ("光幕散开", "易把『幕』画成舞台布帘 → 改用『均匀暖白柔光淡散 / 浓白雾幕向两侧散开』"),
    ("往嘴里塞", "会导致食物残渣黏嘴角跨镜15秒 → 改写『面前堆高空盘/双手持刀叉面对大块美食、嘴角干净清爽』"),
    ("塞满嘴", "会导致食物残渣黏嘴角跨镜15秒 → 改写『面部与嘴角干净清爽』"),
    ("浮空滑板", "易出半截靴子粘发光块悬空穿模 → 改用『挥手高维斥力分海开道 / 踏浪跃起』"),
    ("浮空方块", "易出半截靴子粘发光块悬空穿模 → 改用『单手按实底板变透明垂直穿透』"),
    ("浮空光台", "易出半截靴子粘发光块悬空穿模 → 改用『单手按实底板变透明垂直穿透』"),
    ("掀飞棉被", "必出半空飞被+腿上原被双被子故障 → 改用『真皮躺椅/沙发一把抽走手机』"),
    ("掀被子", "必出双被子穿模故障 → 改用『真皮躺椅/沙发抽走手机』"),
    ("双眼骤然放光", "会被字面渲染成漫威金色激光眼 → 改写『眼神瞬间亮起惊喜神采』"),
    ("眼睛放光", "易被字面渲染成发光激光瞳孔 → 改写『眼神亮起惊喜神采』"),
    ("端庄冷静地坐", "会把角色锁死成僵硬塑料蜡像 → 改用动态破框登场与松弛肢体互动"),
    ("口型克制", "易导致面部僵硬假人感 → 改写『四分之三正侧脸清晰自然张口、眼神生动交流』"),
    ("负号余额", "480p屏幕写正负号文字必出鬼画符乱码 → 改用『透明能量罐底阀漏光亮红灯 vs 充盈满格绿灯』"),
    ("结晶碑", "含『碑』字必触发AI刻满竖排乱码碑文 → 改写『纯净光滑素面红银水晶棱柱』"),
    ("石碑", "含『碑』字必触发AI刻满乱码碑文 → 改写『纯净光滑素面晶体棱柱』"),
    ("刺啦", "紧贴台词正文易被TTS直接读成『刺辣』→ 改写动词『利落拉开』，音效统一放进＜金属拉链拉开声＞"),
    ("敲击桌面", "无手扶瓶杯易出灵异幽灵跳杯 → 改写为『主角双手稳握畅饮』或明确人手操作"),
    ("自主跳动", "无手扶瓶杯易出灵异幽灵跳杯 → 严禁让无手扶容器自行跳动"),
    ("拧开瓶盖", "2cm细微手指拧盖在480p下必穿模 → 改用大轮廓高辨识实景道具，避免 2cm 细微指尖拧转"),
    ("拧瓶盖", "2cm细微手指拧盖在480p下必穿模 → 改用大轮廓高辨识实景道具"),
    ("周星驰", "含真实导演/名人姓名易触发即梦 20115 版权风控 → 改写『港式无厘头夸张喜剧』"),
    ("食神", "含知名电影IP片名易触发即梦 20115 版权风控 → 改写『疯狂美食大宗师』"),
    ("少林足球", "含知名电影IP片名易触发即梦 20115 版权风控 → 改写『夸张喜剧武打韵律』"),
    ("卓别林", "含真实名人姓名易触发即梦 20115 版权风控 → 改写『夸张默片肢体喜剧』"),
    ("漫威", "含知名IP商标易触发即梦 20115 版权风控 → 改写『好莱坞超级大片特效』"),
    ("树懒", "在办公桌场景易触发迪士尼疯狂动物城IP联想导致 20115 版权拦截 → 改写『极其迟缓地慢动作』"),
    ("ARRI", "含注册器材商标名，建议改写『电影级商业摄影』零版权风险"),
    ("右半50%", "特写镜头写『左半50%/右半50%+浅白留白』会触发即梦画出左右硬分屏死白块 → 改写『100%连续全画幅浅景深三分法偏左构图，右侧为自然虚化的暖阳落地窗焦外背景』"),
    ("左半50%", "特写镜头写『左半50%/右半50%+浅白留白』会触发即梦画出左右硬分屏死白块 → 改写『100%连续全画幅浅景深三分法偏左构图』"),
    ("涨红", "面部染色词必触发高饱和荧光玫红油彩脸并跨镜粘滞10+秒 → 改写『自然暖白肤色+瞪圆眼鼓腮跳脚等夸张五官肢体动作』"),
    ("脸通红", "面部染色词必触发荧光红油彩脸粘滞 → 改写『自然暖白肤色+夸张五官肢体动作』"),
    ("憋红脸", "面部染色词必触发荧光红油彩脸粘滞 → 改写『自然暖白肤色+鼓腮瞪眼夸张表情』"),
    ("脸绿", "面部染色词易触发荧光绿油彩脸粘滞 → 改写『自然肤色+嘴角抽搐石化表情』"),
    ("脸色发青", "面部染色词易触发青灰油彩脸粘滞 → 改写『自然肤色+委屈抓狂夸张表情』"),
    ("脸色惨白", "面部染色词易触发死白油彩脸粘滞 → 改写『自然肤色+瞳孔地震夸张表情』"),
    ("白大褂", "易触发抖音/千川医护医疗风控卡审（且禁写『无白大褂』防粉红大象）→ 正向改写『英伦粗花呢西装教授装』或『纯白不锈钢全自动无人洁净产线』"),
    ("白手套", "易触发医护风控或手部染色粘滞 → 正向改写『自然干净裸手』或『全自动机械臂洁净产线』"),
    ("打击乐", "音频粉红大象：写『打击乐』会诱发 HappyWan 自动生成隐形底鼓配乐 → 删去，改写具体实景物体碰撞声效"),
    ("鼓点", "音频粉红大象：提及『鼓点/重鼓点/踩鼓点』易诱发隐形配乐节奏 → 删去，改写『节拍/拍点』或实景物体碰撞声"),
    ("底鼓", "音频粉红大象：提及『底鼓』会反向激活隐形节拍配乐 → 删去，仅正向写『纯人声与清脆物理环境音效（零背景音乐）』"),
    ("钢琴", "音频粉红大象：提及具体乐器（即便带『严禁』）易召出隐形配乐 → 删去，仅正向写『纯人声与清脆物理环境音效（零背景音乐）』"),
    ("拨弦", "音频粉红大象：提及『拨弦』易召出喜剧拨弦配乐 → 删去，仅正向写『纯人声与清脆物理环境音效（零背景音乐）』"),
    ("弦乐", "音频粉红大象：提及『弦乐』易召出隐形配乐 → 删去，仅正向写『纯人声与清脆物理环境音效（零背景音乐）』"),
    ("乐器", "音频粉红大象：负向列举『乐器』会反向激活隐形配乐 → 删去，仅正向写『纯人声与清脆物理环境音效（零背景音乐）』"),
    ("伴奏", "音频粉红大象：提及『伴奏/无伴奏/节奏伴奏』会反向激活隐形 BGM → 删去，仅正向写『纯人声与清脆物理环境音效（零背景音乐）』"),
    ("配乐", "音频粉红大象：提及『配乐/旋律配乐/无配乐』易反向召出 BGM → 删去，改写『纯人声与清脆物理环境音效（零背景音乐）』"),
    ("电子提示音", "音频粉红大象：提及『电子提示音/电子提示音效』（即便带『严禁』）易召出电子叮音 → 删去，改写实景物体碰撞声"),
]

FLAT_VOICE_TRIGGERS = [
    ("沉稳磁性", "会触发冷淡播音腔导致与夸张喜剧画面情绪脱节 → 按角色人设写死具体戏精演法（如飒爽冷幽默点破、正剧肃穆反差、委屈崩溃破音、热血高燃定音）"),
    ("冷静专业", "会触发教科书播报腔破坏喜剧氛围 → 改写『憋笑嘲讽、重音鲜明极富表演张力』"),
    ("稳健播报", "会触发新闻播音腔 → 改写『自然明快、抑扬顿挫充满喜剧感染力』"),
    ("克制播报", "会触发冰冷播音腔 → 改写『表演式标准普通话、情绪滚烫饱满』"),
    ("播音腔", "易引发机械念稿感 → 改写为具体喜剧表演语气指令"),
]

NEGATIVE_BRAND_WORDS = ("不要瞎买", "喝了也白喝", "智商税", "纯属交学费")

SLIP_PRONUNCIATION_WORDS = [
    ("山核桃", "易误读成『山河套』 → 建议审片重点听辨或评估锁音/补音"),
    ("烟酰胺", "易糊音 → 建议锁『烟先安』（后期字幕恢复正字）"),
    ("人参", "易误读成『人称』 → 建议锁『人深』（后期字幕恢复正字）"),
    ("六味地黄", "易误读成『六味定皇』 → 建议审片重点听辨或加逗号断句"),
    ("每公斤体重", "易误读成『体住』 → 建议加逗号重读『体重』"),
    ("拔河", "Wan3 实测稳读成『薄荷』 → 建议重点听辨或提前备局部补音预案"),
    ("不饱和", "易误读成『不表和』 → 建议审片重点听辨"),
    ("动辄", "易误读成『动惹』 → 建议审片重点听辨或换大白话"),
    ("万亩", "连读易误读成『燕母』 → 建议审片重点听辨"),
    ("活口", "易误读成『火口』 → 建议审片重点听辨"),
    ("铁蛋", "易误读成『铁带』 → 建议审片重点听辨"),
    ("花哨", "易误读成『花啸』 → 建议审片重点听辨"),
    ("敞亮", "易误读成『敞两把』 → 建议审片重点听辨"),
    ("往下坠", "『坠』易读成一声『追』 → 建议重点听辨或改『往下塌/掉』"),
    ("还补钙", "易误读成『还储钙』 → 建议审片重点听辨"),
    ("那吃啥", "易误读成『那是啥』 → 建议审片重点听辨"),
]

UPPER_ACRONYM_RE = re.compile(r"(?<![A-Za-z])[A-Z]{3,5}(?![A-Za-z])")

PINYIN_BRACKET_RE = re.compile(r"[（(][a-zA-Zāáǎàēéěèīíǐìōóǒòūúǔùǖǘǚǜ\s]{1,15}[)）]")


def detect_model(title: str, body: str, full_text: str, forced_model: str = "auto") -> str:
    if forced_model != "auto":
        return forced_model
    section_text = f"{title}\n{body}".lower()
    if "seedance" in section_text:
        return "seedance"
    if "happywan" in section_text:
        return "happywan"
    doc_lower = full_text.lower()
    if "dreamina_happywan" in doc_lower or "happywan" in doc_lower:
        return "happywan"
    return "seedance"


BRAND_PACK_KEYWORDS = (
    "瓶", "罐", "桶", "袋", "包装", "摇杯", "全家福", "主品",
    "正装", "盒装", "试喝", "实标", "产品图", "礼盒", "粉瓶", "大桶", "小瓶",
)
NON_BRAND_KEYWORDS = (
    "素面", "真身", "生鲜", "外观图", "实物图", "空景", "场景", "实景",
    "白板", "立牌", "融屏", "尾帧", "检测报告", "论文", "正脸", "全身",
    "半身", "侧视", "三视图", "定妆", "角色", "逆袭态", "痛点", "餐厅", "客厅", "健身房", "书房",
)
NEG_PACK_EXCLUSIONS = ("素面", "无标", "普通杂牌", "廉价")


def _extract_img_descriptions(full_text: str, ref_line: str) -> dict[str, str]:
    desc_map: dict[str, str] = {}

    def _add(ref_key: str, desc_val: str) -> None:
        cleaned = re.sub(r"[`*|]", " ", desc_val).strip()
        if not cleaned:
            return
        if ref_key in desc_map:
            desc_map[ref_key] = f"{desc_map[ref_key]} | {cleaned}"
        else:
            desc_map[ref_key] = cleaned

    # 1. Global Markdown tables / numbered or bulleted asset lines
    for line in full_text.splitlines():
        s = line.strip()
        if "@图片" not in s:
            continue
        if s.startswith("|"):
            cells = [c.strip() for c in s.strip("|").split("|")]
            refs = re.findall(r"@图片\d+", s)
            if len(refs) == 1:
                non_ref = " ".join(c for c in cells if refs[0] not in c and not re.match(r"^[0-9a-f-]{20,}$", c.strip("` ")))
                _add(refs[0], non_ref)
        elif re.match(r"^(?:\d+\.|[-*•])\s+", s):
            refs = re.findall(r"@图片\d+", s)
            if len(refs) == 1:
                stripped = re.sub(r"`?[A-Za-z]:\\[^`\s]+`?", "", s)
                _add(refs[0], stripped)

    # 2. Inline parenthetical descriptions on current segment's `--ref` line (allows backticks around `@图片N`)
    for m in re.finditer(r"(@图片\d+)`?\s*[（(]([^）)]+)[）)]", ref_line):
        _add(m.group(1), m.group(2))

    return desc_map


def _is_product_img_ref(ref: str, desc_map: dict[str, str]) -> bool:
    m = re.match(r"^@图片(\d+)$", ref)
    if not m:
        return False
    desc = desc_map.get(ref, "").strip()
    if not desc:
        return int(m.group(1)) >= 5
    if any(k in desc for k in BRAND_PACK_KEYWORDS) and not any(x in desc for x in NEG_PACK_EXCLUSIONS):
        return True
    if any(k in desc for k in NON_BRAND_KEYWORDS):
        return False
    return False


def _extract_prompt_sections(text: str) -> list[tuple[str, str, str]]:
    for pattern in (r"^##\s+([^\n]+)$", r"^###\s+([^\n]+)$"):
        sections = re.split(pattern, text, flags=re.M)
        found = []
        for idx in range(1, len(sections), 2):
            title = sections[idx].strip()
            body = sections[idx + 1]
            code_match = re.search(r"```text\n(.*?)\n```", body, flags=re.S)
            if code_match:
                found.append((title, body, code_match.group(1)))
        if found:
            return found
    return []


def _find_duration_s(title: str, meta_body: str) -> int | None:
    m = re.search(r"--duration\s+(\d+)", title)
    if m:
        return int(m.group(1))
    m = re.search(r"--duration\s+(\d+)|\bduration\s*[:=]\s*(\d+)", meta_body, flags=re.I)
    if m:
        return int(m.group(1) or m.group(2))
    m = re.search(r"(?<![\d.])(\d{1,2})\s*(?:s\b|秒)(?!/)", title)
    if m:
        return int(m.group(1))
    return None


def _is_final_seg(seg_i: int, checked: int, title: str) -> bool:
    if checked > 1:
        return seg_i == (checked - 1)
    if re.search(r"收官|尾幕|终幕|压轴|片尾|挂车|结尾", title):
        return True
    if re.search(r"HW0?[1-4][A-Za-z]?\b|第\s*[1-4]\s*幕|首幕", title, flags=re.I):
        return False
    return True


def lint_markdown(md_path: pathlib.Path, allow_short_glyphs: bool = False, forced_model: str = "auto") -> int:
    text = md_path.read_text(encoding="utf-8")
    errors = []
    warnings = []
    detected_models = set()

    prompt_sections = _extract_prompt_sections(text)
    checked = len(prompt_sections)
    if checked == 0:
        print(f"WARN: 未在 {md_path} 中检测到 ```text 提示词代码块")
        return 1

    for seg_i, (title, body, prompt) in enumerate(prompt_sections):
        is_final_segment = _is_final_seg(seg_i, checked, title)
        is_archived = any(k in title for k in ("无需重跑", "已锁定", "已通过锁定", "已封神通过", "已出片验收", "下半段用"))
        seg_model = detect_model(title, body, text, forced_model=forced_model)
        detected_models.add(seg_model)

        meta_body = re.sub(r"```text\n.*?\n```", "", body, flags=re.S)
        declared = set()
        ref_line = ""
        ref_match = re.search(r"(?:\*\*)?本段\s*`?--ref`?(?:\*\*)?[：:]\s*([^\n]+)", meta_body)
        if ref_match:
            ref_line = ref_match.group(1)
            declared = set(re.findall(r"@(?:图片|音频|视频)\d+", ref_line))
            used = set(re.findall(r"@(?:图片|音频|视频)\d+", prompt))
            if declared != used:
                errors.append(f"[{title}] --ref 不一致: 声明={sorted(declared)} vs 正文使用={sorted(used)}")
            img_refs = [r for r in declared if r.startswith("@图片")]
            vid_refs = [r for r in declared if r.startswith("@视频")]
            aud_refs = [r for r in declared if r.startswith("@音频")]
            total_refs = len(declared)
            if seg_model == "happywan":
                if len(img_refs) > 50:
                    errors.append(f"[{title}] HappyWan 参考图片超限 ({len(img_refs)} > 50): m2v 上限为 50 张图片")
                if len(vid_refs) > 10:
                    errors.append(f"[{title}] HappyWan 参考视频超限 ({len(vid_refs)} > 10): m2v 上限为 10 条视频")
                if len(aud_refs) > 10:
                    errors.append(f"[{title}] HappyWan 参考音频超限 ({len(aud_refs)} > 10): m2v 上限为 10 条音频")
                if total_refs > 70:
                    errors.append(f"[{title}] HappyWan --ref 总数超限 ({total_refs} > 70): m2v 单节点总素材上限为 70 项")
            else:
                if total_refs > 7:
                    errors.append(
                        f"[{title}] Seedance --ref 数量超限 ({total_refs} > 7): 易触发即梦画布保存 error.code=2，请合并产品合体图或精简引用"
                    )
        elif not is_archived:
            warnings.append(f"[{title}] 未检测到『本段 --ref』声明行，无法执行引用一致性与语义品牌隔离校验")
        desc_map = _extract_img_descriptions(text, ref_line)

        if allow_short_glyphs:
            if '"' in prompt:
                errors.append(f"[{title}] 含英文直引号 '\"'（请统一用中文引号包裹 ≤2 字浮雕字）")
            quoted_spans = re.findall(r"\u201c([^\u201d]*)\u201d", prompt)
            for span in quoted_spans:
                if len(span) > 4:
                    errors.append(f"[{title}] 含超长双引号短语 “{span}”（易触发大白字标题）")
        else:
            for q in ('"', "\u201c", "\u201d"):
                if q in prompt:
                    errors.append(f"[{title}] 含双引号 {repr(q)}（易触发屏幕糊出大白字）")

        for word in PINK_ELEPHANT_WORDS:
            if word in prompt:
                errors.append(f"[{title}] 含粉红大象/乱码触发词: {word}")

        for trigger, advice in RUINOUS_TRIGGERS:
            if trigger in prompt:
                errors.append(f"[{title}] 含实测翻车触发词『{trigger}』: {advice}")

        for trigger, advice in FLAT_VOICE_TRIGGERS:
            if trigger in prompt:
                errors.append(f"[{title}] 含播音腔情绪杀手词『{trigger}』: {advice}")

        pinyin_hits = PINYIN_BRACKET_RE.findall(prompt)
        if pinyin_hits:
            errors.append(f"[{title}] 含括号拼音/英文注音 {pinyin_hits}（易污染语音规划器导致翻倍复读）")

        if not is_final_segment:
            for cam_stare in ("直视镜头", "面向镜头说话", "正对镜头说话"):
                if cam_stare in prompt:
                    errors.append(
                        f"[{title}] 非收官段含『{cam_stare}』（易变成死盯屏幕的电视购物主播，请改写『四分之三正侧脸清晰张口、眼神直视对方交锋』）"
                    )

        if not is_archived:
            clean_prompt_len = len(re.sub(r"\s+", "", prompt))
            if clean_prompt_len > 3100:
                warnings.append(
                    f"[{title}] 单幕正文偏长 ({clean_prompt_len} 字 > 3100 预警): 480P 易丢次要背景动作，建议按单拍主动作聚焦律精简至 2000-2900 字"
                )

        spoken = re.findall(r"\{([^}]*)\}", prompt)
        if not spoken or any(not s.strip() for s in spoken):
            errors.append(f"[{title}] 缺少有效 {{台词}} 块或存在空花括号")
        else:
            all_spoken = "".join(spoken)
            if not is_archived:
                # 0. Non-blocking slip-pronunciation lexicon & UPPERCASE acronym check
                for slip_word, slip_tip in SLIP_PRONUNCIATION_WORDS:
                    if slip_word in all_spoken:
                        warnings.append(f"[{title}] 易滑音词预警『{slip_word}』: {slip_tip}")
                acronyms = sorted(set(UPPER_ACRONYM_RE.findall(all_spoken)))
                for acr in acronyms:
                    warnings.append(
                        f"[{title}] 连写大写英文缩写预警『{acr}』: 易被连读误读（如 GOED→勾-A-D），建议拆空格写作『{' '.join(acr)}』或声明逐字母清晰拼读"
                    )

                # 1. Single-block overload check (>45 clean chars in one {} risks opening stutter & A/V drift)
                for blk in spoken:
                    blk_chars = len(re.sub(r"[，。？！、；：,.?!\s]", "", blk))
                    if blk_chars > 45:
                        errors.append(
                            f"[{title}] 单块 {{台词}} 过长 ({blk_chars}字 > 45字上限): 跨多镜易引发开头加词复读与声画漂移，请沿自然逗号拆成两块"
                        )

                # 2. Brand-safety isolation check (semantic asset parsing: negative copy + branded pack refs)
                neg_hits = [w for w in NEGATIVE_BRAND_WORDS if w in all_spoken]
                prod_hits = sorted(r for r in declared if _is_product_img_ref(r, desc_map))
                if neg_hits and prod_hits:
                    errors.append(
                        f"[{title}] 品牌安全隔离拦截: 台词含负面拉踩词 {neg_hits} 且同时挂载了自家品牌包装参考 {prod_hits}！"
                        " 极易导致自家摇杯/大桶串镜入负面画面，请将拉踩段独立拆为 7-10s 无自家品牌包装的隔离段"
                    )

            dur_s = _find_duration_s(title, meta_body)
            if dur_s is not None:
                if not is_archived and seg_model == "happywan" and dur_s > 25:
                    errors.append(
                        f"[{title}] HappyWan 单幕时长超 25s 音色衰减红线 ({dur_s}s > 25s): 实测超25s尾段易变声发虚，请拆分为两幕 (18-25s)"
                    )
                spoken_chars = len(re.sub(r"[，。？！、；：,.?!\s]", "", all_spoken))
                cps = spoken_chars / dur_s if dur_s > 0 else 99.0
                if cps > 6.0:
                    errors.append(
                        f"[{title}] 语速超载 ({spoken_chars}字 / {dur_s}s = {cps:.2f}字/s > 6.0字/s上限): 必触发2倍速念经与吞整句，请拉长秒数(≤18s)或拆分段落至4.5-5.6字/s"
                    )
                if not is_archived and dur_s >= 8 and cps < 3.5:
                    errors.append(
                        f"[{title}] 语速偏慢复读高危 ({spoken_chars}字 / {dur_s}s = {cps:.2f}字/s < 3.5字/s下限): TTS提前念完极易重复念两遍，请缩短秒数或并句"
                    )
                if not is_archived and len(spoken) >= 5 and cps > 5.4:
                    errors.append(
                        f"[{title}] 多轮对白挤占隐形超速 ({len(spoken)}段台词块, {spoken_chars}字 / {dur_s}s = {cps:.2f}字/s > 5.4字/s多轮上限): 请拆分为两段从容生成"
                    )
            elif not is_archived:
                warnings.append(f"[{title}] 未检测到有效时长（--duration N / Ns），已跳过 25s 红线与语速校验，请补充时长参数")

    if errors:
        print(f"FAIL ({len(errors)} 项拦截) - {md_path.name}:")
        for err in errors:
            print(f"  - {err}")
        if warnings:
            print(f"WARN ({len(warnings)} 项预警，不阻断):")
            for w in warnings:
                print(f"  - {w}")
        return 1

    if detected_models == {"happywan"}:
        model_label = "HappyWan(图≤50/视≤10/音≤10/总≤70|≤25s)"
    elif detected_models == {"seedance"}:
        model_label = "Seedance(--ref≤7)"
    else:
        model_label = "混合模型(HappyWan图≤50/视≤10/音≤10/总≤70|≤25s | Seedance≤7)"

    print(
        f"PASS v3.3 (共校验 {checked} 段提示词，{model_label}匹配 / 0播音腔 / 0视听粉红大象 / 语义品牌安全隔离 / 逐句字速防抖) - {md_path.name}"
    )
    if warnings:
        print(f"WARN ({len(warnings)} 项预警，不阻断):")
        for w in warnings:
            print(f"  - {w}")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Lint Jimeng HappyWan & Seedance prompt markdown (v3.3).")
    parser.add_argument("path", type=pathlib.Path, help="Path to prompt markdown file")
    parser.add_argument("--allow-short-glyphs", action="store_true", help="Allow <=4 char Chinese quotes for embossed glyphs")
    parser.add_argument(
        "--model",
        choices=("auto", "happywan", "seedance"),
        default="auto",
        help="Override target model ref limits (default: auto-detect per section/document)",
    )
    args = parser.parse_args()
    sys.exit(lint_markdown(args.path, allow_short_glyphs=args.allow_short_glyphs, forced_model=args.model))


if __name__ == "__main__":
    main()
