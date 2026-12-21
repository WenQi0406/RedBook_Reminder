import json, os, re, sqlite3, time, logging
from pathlib import Path
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from datetime import datetime
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
DATA = Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / "BayRent"
BASE = 'https://www.xiaohongshu.com'
RETRY_DELAYS = (30, 60, 120)
MANUAL_PAUSE_PATTERN = re.compile(r'登录|验证|访问频繁|访问异常|访问受限|请登录|推送失败')

def say(msg):
    print(datetime.now().strftime('%m-%d %H:%M:%S'), msg, flush=True)
    logging.info(msg)

def describe_error(err):
    lines = [line.strip() for line in str(err).splitlines() if line.strip()]
    message = ' '.join(lines[0].split()) if lines else ''
    if not message:
        return type(err).__name__
    if len(message) > 240:
        message = message[:237] + '...'
    if isinstance(err, ValueError):
        return message
    return f'{type(err).__name__}: {message}'

def mask_bark_key(key):
    if len(key) <= 7:
        return '*' * len(key) + f' ({len(key)} chars)'
    return f'{key[:3]}...{key[-4:]} ({len(key)} chars)'

def can_auto_retry(err):
    return not MANUAL_PAUSE_PATTERN.search(describe_error(err))

def notify(key, title, body, url=''):
    say(f'{title} | {body} {url}')
    if os.name == 'nt':
        import winsound
        winsound.MessageBeep()
    if not key:
        return True
    payload = dict(device_key=key, title=title, body=body, group='BayRent')
    if url:
        payload['url'] = url
    try:
        req = Request('https://api.day.app/push', json.dumps(payload).encode(),
                      {'Content-Type':'application/json'})
        with urlopen(req, timeout=10) as resp:
            if json.load(resp).get('code') == 200:
                return True
    except HTTPError as err:
        say(f'Bark 请求失败 HTTP {err.code}，请检查 Device Key')
    except Exception as err:
        say('Bark 请求异常 ' + type(err).__name__)
    say('Bark 未确认送达，请查看本地记录')
    return False

def init(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS sources(q TEXT PRIMARY KEY);
    CREATE TABLE IF NOT EXISTS notes(id TEXT PRIMARY KEY, q TEXT, title TEXT,
      url TEXT, status TEXT, found TEXT DEFAULT (datetime('now','localtime')));
    """)

def record(db, cfg, q, rows):
    first = not db.execute('SELECT 1 FROM sources WHERE q=?',(q,)).fetchone()
    count = 0
    with db:
        for ident, title in rows:
            if any(x.casefold() in title.casefold() for x in cfg['exclude']):
                status = 'excluded'
            else:
                status = 'baseline' if first else 'pending'
            url = BASE + '/explore/' + ident
            added = db.execute('INSERT OR IGNORE INTO notes(id,q,title,url,status) VALUES(?,?,?,?,?)',
                               (ident,q,title,url,status)).rowcount
            count += added
        db.execute('INSERT OR IGNORE INTO sources VALUES(?)',(q,))
    say(f"{q} | 读取 {len(rows)} 条，首次见到 {count} 条" + ('，首次建档不通知' if first else ''))

def deliver(db, key, cfg):
    for ident,q,title,url in db.execute("SELECT id,q,title,url FROM notes WHERE status='pending' ORDER BY rowid").fetchall():
        prices = re.findall(r'[$＄]\s*(\d{1,2},?\d{3})(?!\d)',title)
        hint = '价格待核实'
        if prices:
            hint = '标价在预算内' if int(prices[0].replace(',','')) <= cfg['budget'] else '标价超预算，留意补贴'
        if not notify(key, '新发现 · '+q, title+' | '+hint, url):
            return False
        with db:
            db.execute("UPDATE notes SET status='sent' WHERE id=?",(ident,))
    return True

def guard(page):
    text = page.locator('body').inner_text(timeout=5000)
    if re.search('扫码登录|登录后查看|登录后搜索|请先登录|安全验证|完成验证|访问频繁|访问异常|滑块验证|请登录后',text) or \
       page.locator('.login-container:visible, .login-modal:visible, iframe[src*="captcha"]:visible').count():
        raise ValueError('请检查登录、验证码或访问限制')

def _is_selected(locator):
    return bool(locator.evaluate("""el => {
      let current = el;
      for (let i = 0; current && i < 3; i += 1, current = current.parentElement) {
        if (current.getAttribute('aria-selected') === 'true' ||
            current.getAttribute('aria-checked') === 'true' ||
            current.getAttribute('aria-current') === 'true' ||
            current.getAttribute('data-selected') === 'true') return true;
        const cls = current.getAttribute('class') || '';
        if (/(^|[\\s_-])(active|selected|current)([\\s_-]|$)/i.test(cls)) return true;
      }
      return false;
    }"""))

def _visible_locator(locator):
    for index in range(locator.count()):
        candidate = locator.nth(index)
        if candidate.is_visible():
            return candidate
    return None

def _wait_visible(locator, timeout=4000):
    try:
        locator.first.wait_for(state='visible', timeout=timeout)
    except Exception:
        return None
    return _visible_locator(locator)

def latest(page):
    options = page.get_by_text(re.compile(r'^最新(?:发布|更新)?$'))
    option = _visible_locator(options)
    if option is None:
        menus = page.locator('.filter, .sort, [class*="filter"], [class*="sort"]')
        menu = _wait_visible(menus, timeout=10000)
        if menu is None:
            menus = page.get_by_text(re.compile(r'^(筛选|排序)$'))
            menu = _wait_visible(menus, timeout=4000)
        if menu is None:
            raise ValueError('页面没有“最新”排序选项或筛选入口，无法确认最新结果')
        try:
            menu.hover(timeout=4000)
            option = _wait_visible(options, timeout=1500)
        except Exception:
            option = None
        if option is None:
            try:
                menu.click(timeout=4000)
                option = _wait_visible(options)
            except Exception:
                option = None
    if option is None:
        raise ValueError('打开筛选菜单后仍没有“最新”排序选项')
    tags = page.locator('.tags').filter(has_text=re.compile(r'^\s*最新(?:发布|更新)?\s*$'))
    tag = _visible_locator(tags)
    if tag is not None:
        option = tag
    option.evaluate('el => el.click()')
    selected = _is_selected(option)
    if not selected:
        page.wait_for_timeout(250)
        try:
            selected = _is_selected(option)
        except Exception:
            selected = False
    if not selected:
        raise ValueError('点击“最新”后未确认选中状态，暂停以避免错误建档')
    page.mouse.move(5,5)
    page.wait_for_timeout(2500)

def extract(page):
    cards = page.locator('section.note-item, .note-item, [data-testid="note-item"]')
    try:
        cards.first.wait_for(state='visible',timeout=10000)
    except Exception as exc:
        raise ValueError('没有读到笔记卡片，请检查登录状态、访问限制或网页布局') from exc
    data = cards.evaluate_all("""cards => cards.map(c => [
      c.querySelector('a[href*="/explore/"],a[href*="/search_result/"]')?.href,
      c.querySelector('.title, .note-title')?.innerText || c.querySelector('img')?.alt
    ])""")
    result = {}
    for url,title in data:
        u = urlsplit(url or '')
        match = re.fullmatch(r'/(?:explore|search_result)/([a-fA-F0-9]{24})/?',u.path)
        if match and u.hostname == 'www.xiaohongshu.com' and title and title.strip():
            result[match[1]] = ' '.join(title.split())[:180]
    if not result:
        raise ValueError('没有读到有效标题和链接，请检查登录状态、访问限制或网页布局')
    return list(result.items())

def scan(page,q,cfg):
    page.goto(BASE+'/search_result?keyword='+quote(q)+'&source=web_search_result_notes',
              wait_until='domcontentloaded',timeout=45000)
    page.wait_for_timeout(3000)
    guard(page)
    if cfg['latest_required']:
        try:
            latest(page)
        except Exception as exc:
            raise ValueError('未能选择“最新”：' + describe_error(exc)) from exc
    guard(page)
    return extract(page)

def main():
    DATA.mkdir(parents=True,exist_ok=True)
    logging.basicConfig(filename=DATA/'activity.log',encoding='utf-8',level=logging.INFO,
                        format='%(asctime)s %(message)s')
    cfg = json.loads((ROOT/'config.json').read_text(encoding='utf-8-sig'))
    if not cfg['keywords'] or cfg['minutes'] < 1:
        raise ValueError('请检查关键词和间隔')
    db = sqlite3.connect(DATA/'history.db')
    init(db)
    print('湾区转租监控 | 数据目录', DATA)
    print('启用 Bark 后会把标题、关键词和公开链接发给 api.day.app。直接回车只用本地提示音和日志。')
    while True:
        key = input('Bark Device Key 或示例网址（输入可见，仅本机使用，不保存）: ').strip()
        if not key:
            break
        if key.startswith('https://api.day.app/'):
            key = urlsplit(key).path.split('/')[1]
        print(f'Bark Key 已输入：{mask_bark_key(key)}')
        if re.fullmatch(r'[\w-]{8,128}',key) and notify(key,'BayRent 测试','请确认手机收到这条消息'):
            if input('已收到？输入 y 确认，其他键重新设置: ').strip().lower() == 'y':
                break
        else:
            print('请检查 Key 或网络')
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(str(DATA/'browser'),headless=False)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(BASE+'/explore',wait_until='commit',timeout=60000)
            input('在弹出的浏览器完成登录，再回这里按回车。运行时请勿操作此窗口。')
            retry_attempt = 0
            while True:
                try:
                    if not deliver(db,key,cfg):
                        raise ValueError('推送失败，待发送记录已保留')
                    for q in cfg['keywords']:
                        rows = scan(page,q,cfg)
                        record(db,cfg,q,rows)
                        if not deliver(db,key,cfg):
                            raise ValueError('推送失败，待发送记录已保留')
                    retry_attempt = 0
                    say(f"本轮完成，{cfg['minutes']} 分钟后继续。Ctrl+C 停止")
                    time.sleep(cfg['minutes']*60)
                except Exception as err:
                    reason = describe_error(err)
                    say('监控暂停原因 | ' + reason)
                    if page.is_closed():
                        break
                    if can_auto_retry(err) and retry_attempt < len(RETRY_DELAYS):
                        delay = RETRY_DELAYS[retry_attempt]
                        retry_attempt += 1
                        say(f'将在 {delay} 秒后自动重试（第 {retry_attempt}/{len(RETRY_DELAYS)} 次），不会建立本轮记录')
                        time.sleep(delay)
                        continue
                    notify(key,'BayRent 已暂停',reason+'，请查看电脑')
                    input('处理完毕按回车重新检查，或 Ctrl+C 退出。访问受限请停止。')
                    retry_attempt = 0
        finally:
            ctx.close()

if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('监控已停止')
