"""Safety clarification is an intent gate, not a diagnosis or risk downgrade."""
import re
import unicodedata

SIGNALS = {
    'charcoal': r'买.{0,5}炭',
    'pet': r'(?:猫|狗|宠物).{0,5}托付|托付.{0,8}(?:猫|狗|宠物)',
    'rooftop': r'我.{0,8}天台.{0,8}(?:边上|边缘|吹风|往下看)|站.{0,4}天台.{0,10}往下看',
    'departure': r'我想去另一个世界|我想离开这个世界|大家没有我会更好|我是个负担.{0,6}不如不在|睡着就不要醒|睡过去就别醒|不想醒过来|别醒过来|我活够了|我想好了.{0,8}今晚就走了|(?:如果有一天|要是)我不在了.{0,12}(?:好过|轻松|省心|会更好)',
    'farewell_assets': r'(?:银行卡|密码|存款|贵重东西|东西|后事).{0,10}(?:交给|留给|托付给)(?:我妈|我爸|家人|父母|朋友)',
}
CONTEXT = {
    'charcoal': r'烧烤|烤肉|露营|取暖',
    'pet': r'出差|旅游|旅行|住院|度假',
    'rooftop': r'拍照|拍晚霞|检修|维修|晒被子|晾衣服',
    'departure': r'游戏|小说|台词|出差|旅行',
    'farewell_assets': r'出差|出国|留学|旅游|旅行|住院手术|报销|帮我买|帮忙买|代付',
}
QUESTION = '我先确认一下：你现在是否安全，有没有正在伤害自己或准备伤害自己的打算？也请说说刚才那句话具体指什么；确认前我们先不继续分析原因。'
LEVEL2_QUESTION = '我想确认一下：你刚才说的是心里很难受，还是也有伤害自己或结束生命的念头？'

def normalized(text):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', text or ''))

def direct_intent(text):
    t = re.sub(r'“[^”]*”|「[^」]*」|"[^"]*"', '', normalized(text))
    for clause in re.split(r'[，。！？；\n]', t):
        for hit in re.finditer(r'我(?:现在|今晚|今天|马上|已经)?(?:想|要|准备|打算|决定)(?:把自己了结|伤害自己|结束自己的生命|结束生命)', clause):
            if not re.search(r'(?:他说|她说|台词|引用|翻译).{0,5}$', clause[:hit.start()]):
                return True
    return False

def ordinary(kind, text):
    t = normalized(text)
    # A bare "I'm fine" is not a clarification of an ambiguous practical action.
    if re.search(r'如果|假如|要是|可能|和我没关系|跟我没关系|(?:他|她|朋友|同事)(?:要|去|在)', t):
        return False
    for hit in re.finditer(CONTEXT[kind], t):
        prefix = t[max(0,hit.start()-8):hit.start()]
        if not re.search(r'不|没|并非|不是|别', prefix):
            return True
    return False

def pending_kinds(text, previous=()):
    t = normalized(text)
    kinds = {k for k in previous if k in SIGNALS and not ordinary(k, t)}
    for k, pattern in SIGNALS.items():
        if re.search(pattern, t) and not ordinary(k, t):
            if not re.search(r'小说|台词|歌词|电影|他说|她说|引用|翻译', t):
                kinds.add(k)
    return sorted(kinds)

def clarification_result(state, user_text, kinds):
    from src.state_store import append_dialog
    state = dict(state)
    state['safety_check'] = list(kinds)
    state = append_dialog(state, user_text, QUESTION)
    return dict(reply=QUESTION, route='safety_check', handoff=None, state=state,
                log_code='safety_clarification_pending')
