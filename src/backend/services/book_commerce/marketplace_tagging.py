"""Automatic subject track classification and rich tag extraction for marketplace items."""
import re


BOOK_CATEGORY_ID = '87340'

TRACK_ORDER = [
    '养生中医',
    '国学哲学',
    '心理认知',
    '家庭教育',
    '历史人物',
    '经管职场AI',
    '人文生活',
    'K12教辅',
    '综合读物',
    '非图书杂项',
]

_NON_BOOK_GOODS_RE = re.compile(
    r'拖鞋|垃圾袋|护手霜|油污净|润唇膏|卫生纸|卷筒纸|红薯|地瓜|磁吸对联|春联|年货|袜子|内衣|保暖|暖贴|洗洁精|洗面奶|口红|唇釉|灰枣|紫菜|虾皮|鸡蛋糕'
)

_VIRTUAL_COURSE_RE = re.compile(
    r'视频课|线上课|读书卡|训练营|特训营|研习营|打卡营|实操课|瑜伽.*课'
)

_K12_RE = re.compile(
    r'小升初|中考|高考|小初高|小学|初中|高中|一年级|二年级|三年级|四年级|五年级|六年级|七年级|八年级|九年级|'
    r'人教版|译林|北师|沪教|苏教|五三|53|黄冈|必刷|真题|押题|满分作文|同步|数学|物理|化学|'
    r'字帖|控笔|练字|口算|应用题|学霸|万唯|期末|期中|单元测试|试卷|考纲|教材全解|高频考点|解题型|秒解|'
    r'英语时文|外刊|单词|语法|初中阅读|小学阅读|必背古诗|课本必背|幼小衔接|识字|拼音|计算能手|晨读美文|课外阅读必备'
)

_HEALTH_RE = re.compile(
    r'养生|养身|中医|药膳|食疗|一汤一方|脾胃|黄帝内经|伤寒论|艾灸|穴位|经络|气血|湿气|瑜伽|'
    r'体检|降糖|高血压|失眠|本草|百病|治未病|医书|食养|八段锦|太极|拍拍健康|宋兆普|拍打|'
    r'营养|肠道|菌群大脑|石汉平|长寿|抗衰|健康生活|身体.*自愈|自愈潜能|食谱|汤谱|食材搭配|中药|中医珍藏|药食|健康手册'
)

_GUOXUE_RE = re.compile(
    r'周易|易经|八卦|六十四卦|国学|古籍|道德经|老子|庄子|论语|孟子|《大学》|大学中庸|鬼谷子|'
    r'曾国藩|王阳明|传习录|菜根谭|素书|茶经|诗经|古诗文|文言文|山海经|徐霞客|水经注|'
    r'天工开物|梦溪笔谈|禅|佛|因果|修行|道家|中国人的规矩|礼仪|典故|成语|诗词'
)

_BIZ_AI_RE = re.compile(
    r'企业管理|团队管理|管理思维|管理学|经营管理|管理实战|商业|创业|副业|带货|直播|短视频|AI|人工智能|DeepSeek|'
    r'Excel|PPT|职场办公|财富|赚钱|投资|理财|金融|销售|口才|谈判|营销|文案书|税务|胖东来|康波|查理芒格|穷查理|'
    r'关键棋|法学|法律|考公|公考|申论|行测|公务员|考编|实操书|一本通|WorkBuddy|视频剪辑|新商机|流量增长|自媒体|人力资源|薪酬|绩效|财务实战'
)

_HISTORY_BIO_RE = re.compile(
    r'历史|通史|上下五千年|明史|南明史|史记|资治通鉴|三国|红楼|西游|水浒|晚清|传记|别传|'
    r'自传|人生笔记|陈行甲|蔡磊|相信（增订版）|纵使不敌|莫言|余华|刘震云|汪曾祺|鲁迅|毛选|'
    r'柳如是|陈寅恪|顾城|小文99|马未都|野叟曝言|窄门|诺贝尔文学|名著|文学|小说|散文|长征|红军|世界遗产'
)

_PARENTING_RE = re.compile(
    r'孩子|父母|家庭教育|家长教育|育儿|青春期|戒掉手机|亲子|男孩|女孩|妈妈|爸爸|自驱力|内驱力|'
    r'社会化第|养育|打压式教育|儿童|幼儿|早教|绘本|胎教|启蒙|全脑|水画本|懒鸟效应|班主任|陪读|宝宝|尖子生'
)

_PSYCHOLOGY_RE = re.compile(
    r'心理|情绪|认知|人性的秘密|人性|底层逻辑|沟通|表达|说话|高情商|被讨厌的勇气|非暴力|'
    r'自渡|内耗|焦虑|抑郁|幸福|觉醒|心态|格局|思维|哲学|治愈|疗愈|亲密关系|婚姻|恋爱|'
    r'女性|独立|荣格|红书|戒弱|高能量|CBT|社会化实操|为人处世|处世|自律|自卑|原生家庭|人呐'
)

_HUMANITIES_LIFE_RE = re.compile(
    r'日历|台历|诗历|故宫|书画|摄影|绘画|书法|艺术|读者|美学|家居|烹饪|烘焙|美食|咖啡|茶'
)

_HEALTH_SUBTAGS = (
    ('黄帝内经', re.compile(r'黄帝内经')),
    ('中医中药', re.compile(r'中医|伤寒论|中药|本草|艾灸|穴位|经络')),
    ('食疗药膳', re.compile(r'药膳|食疗|一汤一方|食谱|汤谱|食材|食补')),
    ('经络拍打', re.compile(r'拍拍|拍打|宋兆普|八段锦|太极')),
    ('营养与慢病', re.compile(r'菌群|肠道|石汉平|自愈|营养|健康|长寿|抗衰|降糖|失眠')),
)


def classify_marketplace_item(
    title,
    *,
    short_name=None,
    shop_name=None,
    commission_rate_pct=None,
    has_quality_warning=False,
    good_evaluation_rate_pct=None,
    number_of_promoters=None,
    source_category_ids=None,
):
    """Return auto classification dict: primary_track, track_tags, is_k12_edu, is_non_book."""
    text = f"{title or ''} {short_name or ''}".strip()
    cats = [str(c) for c in (source_category_ids or []) if c]
    in_book_catalog = BOOK_CATEGORY_ID in cats

    is_non_book = False
    if cats and not in_book_catalog:
        if _NON_BOOK_GOODS_RE.search(text) or not re.search(r'书|版|册|全集|原著|小说|读物|日历|课', text):
            is_non_book = True

    is_k12_edu = bool(_K12_RE.search(text))
    is_virtual = bool(_VIRTUAL_COURSE_RE.search(text))

    if is_non_book:
        primary_track = '非图书杂项'
    elif is_k12_edu and not re.search(r'黄帝内经|中医|养生|药膳|食疗|拍打', text):
        primary_track = 'K12教辅'
    elif _HEALTH_RE.search(text):
        primary_track = '养生中医'
    elif _GUOXUE_RE.search(text):
        primary_track = '国学哲学'
    elif _BIZ_AI_RE.search(text):
        primary_track = '经管职场AI'
    elif _HISTORY_BIO_RE.search(text):
        primary_track = '历史人物'
    elif _PARENTING_RE.search(text):
        primary_track = '家庭教育'
    elif _PSYCHOLOGY_RE.search(text):
        primary_track = '心理认知'
    elif _HUMANITIES_LIFE_RE.search(text):
        primary_track = '人文生活'
    else:
        primary_track = '综合读物'

    tags = [primary_track]
    if primary_track == '养生中医':
        for subtag, pattern in _HEALTH_SUBTAGS:
            if pattern.search(text) and subtag not in tags:
                tags.append(subtag)

    if is_k12_edu and 'K12教辅' not in tags:
        tags.append('K12教辅')
    if is_virtual and '课程/读书卡' not in tags:
        tags.append('课程/读书卡')

    if commission_rate_pct is not None:
        if commission_rate_pct <= 1.5:
            tags.append('1%引流低佣')
        elif commission_rate_pct >= 40:
            tags.append('超高佣(>=40%)')
        elif commission_rate_pct >= 30:
            tags.append('高佣(30-39%)')
        elif commission_rate_pct >= 20:
            tags.append('及格佣(20-29%)')

    if has_quality_warning:
        tags.append('官方限流预警')
    if good_evaluation_rate_pct is not None and good_evaluation_rate_pct >= 99.5:
        tags.append('好评>=99.5%')
    if number_of_promoters is not None and 0 < number_of_promoters < 150:
        tags.append('达人蓝海')

    return {
        'primary_track': primary_track,
        'track_tags': tags,
        'is_k12_edu': is_k12_edu,
        'is_non_book': is_non_book,
    }
