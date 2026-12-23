import json, os, random, re, socket, sqlite3, time, logging
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from datetime import datetime
from playwright.sync_api import TimeoutError as BrowserTimeout, sync_playwright
from analysis import AnalysisResult, create_analysis_provider

ROOT = Path(__file__).resolve().parent
DATA = Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / "BayRent"
LOG_DIR = ROOT / 'log'
ACTIVITY_LOG = LOG_DIR / 'activity.log'
ERROR_LOG = LOG_DIR / 'errors.log'
MAX_ERROR_RECORDS = 200
LOGGER = logging.getLogger('bayrent')
BASE = 'https://www.xiaohongshu.com'
ACCOUNT_REGIONS = {
    '1': ('cn', '中国账号', 'https://www.xiaohongshu.com', 'browser'),
    '2': ('overseas', '海外账号', 'https://www.rednote.com/zh', 'browser-overseas'),
}
RETRY_DELAYS = (30, 60, 120)
MANUAL_PAUSE_PATTERN = re.compile(r'登录|验证|访问频繁|访问异常|访问受限|请登录|推送失败')


def poll_interval_bounds(cfg):
    minimum = cfg.get('minutes', 5)
    maximum = cfg.get('minutes_max', minimum)
    if not isinstance(minimum, int) or isinstance(minimum, bool) or \
       not isinstance(maximum, int) or isinstance(maximum, bool):
        raise ValueError('minutes 和 minutes_max 必须是整数')
    if minimum < 1 or maximum < minimum:
        raise ValueError('请检查 minutes 和 minutes_max，必须满足 1 <= minutes <= minutes_max')
    return minimum, maximum


def choose_poll_delay_minutes(cfg):
    minimum, maximum = poll_interval_bounds(cfg)
    return random.randint(minimum, maximum)


class SiteAdapter:
    """统一搜索流程，具体站点差异由区域适配器实现。"""

    region_key = ''
    region_name = ''
    base_url = ''
    profile_name = ''
    supports_latest = True

    def search_url(self, keyword):
        return self.base_url + '/search_result?keyword=' + quote(keyword) + '&source=web_search_result_notes'

    def explore_url(self):
        return self.base_url + '/explore'

    def note_url(self, ident):
        return self.base_url + '/explore/' + ident

    def select_latest(self, page):
        raise NotImplementedError

    def extract(self, page):
        return extract(page, self.base_url)


class ChinaSiteAdapter(SiteAdapter):
    region_key = 'cn'
    region_name = '中国账号'
    base_url = 'https://www.xiaohongshu.com'
    profile_name = 'browser'

    def select_latest(self, page):
        latest(page)


class OverseasSiteAdapter(SiteAdapter):
    region_key = 'overseas'
    region_name = '海外账号'
    base_url = 'https://www.rednote.com/zh'
    profile_name = 'browser-overseas'
    supports_latest = True

    def select_latest(self, page):
        # 海外版的“最新”位于“筛选”面板的“排序依据”区域，交互入口名称不同，
        # 但选项状态仍由统一的 latest 流程确认。
        latest(page)


def create_site_adapter(region_key):
    adapters = {'cn': ChinaSiteAdapter, 'overseas': OverseasSiteAdapter}
    try:
        return adapters[region_key]()
    except KeyError as exc:
        raise ValueError('不支持的账号区域：' + str(region_key)) from exc


def prepare_config_for_adapter(adapter, cfg):
    if adapter.supports_latest or not cfg['latest_required']:
        return cfg
    print(f'{adapter.region_name}当前没有可验证的“最新”排序入口。')
    print('输入 y 按站点默认顺序继续；程序会在日志中标记“默认顺序”，不会将其称为“最新”。')
    if input('是否继续？输入 y 确认，其他键退出: ').strip().lower() != 'y':
        return None
    accepted = dict(cfg)
    accepted['latest_required'] = False
    return accepted


class MonitorFacade:
    """监控门面：主流程只依赖这一个入口，不感知区域页面差异。"""

    def __init__(self, adapter):
        self.adapter = adapter

    def scan(self, page, keyword, cfg):
        navigate_to_search(page, self.adapter.search_url(keyword))
        page.wait_for_timeout(3000)
        guard(page)
        if cfg['latest_required']:
            try:
                self.adapter.select_latest(page)
            except Exception as exc:
                raise ValueError('未能选择“最新”：' + describe_error(exc)) from exc
        elif not self.adapter.supports_latest:
            say(f'{self.adapter.region_name}未提供可验证的“最新”排序，按站点默认顺序读取（latest_required=false）')
        guard(page)
        return self.adapter.extract(page)


def _same_search_navigation(actual_url, target_url):
    actual = urlsplit(actual_url or '')
    target = urlsplit(target_url or '')
    actual_host = (actual.hostname or '').lower()
    target_host = (target.hostname or '').lower()
    if actual_host != target_host:
        return False
    if actual.path.rstrip('/') != target.path.rstrip('/'):
        return False
    actual_keyword = parse_qs(actual.query).get('keyword', [''])[0]
    target_keyword = parse_qs(target.query).get('keyword', [''])[0]
    return bool(actual_keyword) and actual_keyword == target_keyword


def navigate_to_search(page, target_url):
    try:
        page.goto(target_url, wait_until='domcontentloaded', timeout=45000)
    except Exception:
        # xiaohongshu may normalize /search_result to /search_result/ with a
        # second navigation. Playwright reports the first navigation as
        # interrupted even though the intended search page is now loading.
        if not _same_search_navigation(page.url, target_url):
            raise
        say(f'搜索页 URL 已规范化 | {page.url}', logging.WARNING)
        page.wait_for_load_state('domcontentloaded', timeout=10000)

def say(msg, level=logging.INFO):
    print(datetime.now().strftime('%m-%d %H:%M:%S'), msg, flush=True)
    LOGGER.log(level, msg)

def configure_logging():
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    for handler in list(LOGGER.handlers):
        LOGGER.removeHandler(handler)
        handler.close()
    LOGGER.setLevel(logging.INFO)
    LOGGER.propagate = False
    handler = logging.FileHandler(ACTIVITY_LOG, encoding='utf-8')
    handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
    LOGGER.addHandler(handler)

def append_error_record(message):
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    records = []
    if ERROR_LOG.exists():
        records = ERROR_LOG.read_text(encoding='utf-8').splitlines()
    records.append(f'{datetime.now():%Y-%m-%d %H:%M:%S} ERROR {message}')
    records = records[-MAX_ERROR_RECORDS:]
    temp_path = ERROR_LOG.with_suffix('.tmp')
    temp_path.write_text('\n'.join(records) + '\n', encoding='utf-8')
    temp_path.replace(ERROR_LOG)

def log_error(message):
    say(message, logging.ERROR)
    try:
        append_error_record(message)
    except OSError as err:
        LOGGER.error('无法写入 errors.log: %s', type(err).__name__)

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

def select_region():
    print('账号区域：1) 中国账号（xiaohongshu.com）  2) 海外账号（rednote.com/zh）')
    while True:
        region = ACCOUNT_REGIONS.get(input('请选择账号区域（1/2）: ').strip())
        if region:
            return region
        print('请输入 1 或 2')


def select_keywords(defaults):
    prompt = '输入租房搜索词（如 LA转租、丹佛出租、亚特兰大转租）'
    if defaults:
        prompt += '，回车使用 ' + '、'.join(defaults)
    while True:
        keyword = input(prompt + '：').strip()
        if keyword:
            return [keyword]
        if defaults:
            return list(defaults)
        print('请输入一个搜索词')


class BarkRetryableError(Exception):
    pass


class BarkUncertainError(Exception):
    pass


def announce(title, body, url, level):
    say(f'{title} | {body} {url}', level)
    if os.name == 'nt':
        import winsound
        winsound.MessageBeep()


def notify(key, title, body, url='', level=logging.INFO, *, queued=False):
    if not queued or not key:
        announce(title, body, url, level)
    if not key:
        return True
    payload = dict(device_key=key, title=title, body=body, group='BayRent')
    if url:
        payload['url'] = url
    try:
        req = Request('https://api.day.app/push', json.dumps(payload).encode(),
                      {'Content-Type':'application/json'})
        with urlopen(req, timeout=10) as resp:
            code = json.load(resp).get('code')
    except HTTPError as err:
        code = err.code
    except URLError as err:
        reason = type(err.reason).__name__
        if queued and isinstance(err.reason, (ConnectionRefusedError, socket.gaierror)):
            raise BarkRetryableError(f'Bark 连接未建立（{reason}）') from err
        if queued:
            raise BarkUncertainError(f'Bark 送达结果未知（{reason}）') from err
        log_error(f'Bark 请求异常 {reason}')
        return False
    except Exception as err:
        reason = type(err).__name__
        if queued:
            raise BarkUncertainError(f'Bark 送达结果未知（{reason}）') from err
        log_error(f'Bark 请求异常 {reason}')
        return False
    if code == 200:
        if queued:
            announce(title, body, url, level)
        return True
    if queued and code == 429:
        # The service rate-limited this request. Let its operator decide when to resume.
        log_error('Bark 请求受限（429），当前记录已保留')
        return False
    if queued and (type(code) is not int or not 400 <= code < 500 or code == 408):
        raise BarkUncertainError('Bark 未返回明确的送达或拒绝结果')
    log_error(f'Bark 拒绝请求（状态 {code if type(code) is int else "未知"}）')
    return False

def init(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS sources(q TEXT PRIMARY KEY);
    CREATE TABLE IF NOT EXISTS notes(id TEXT PRIMARY KEY, q TEXT, title TEXT,
      url TEXT, status TEXT, found TEXT DEFAULT (datetime('now','localtime')));
    CREATE TABLE IF NOT EXISTS note_analysis(
      note_id TEXT PRIMARY KEY, provider TEXT, model TEXT, result TEXT,
      analyzed TEXT DEFAULT (datetime('now','localtime'))
    );
    """)

def merge_legacy_history(db, legacy_path):
    if not legacy_path.exists():
        return
    legacy = sqlite3.connect(legacy_path)
    try:
        init(legacy)
        with db:
            for (q,) in legacy.execute('SELECT q FROM sources').fetchall():
                db.execute('INSERT OR IGNORE INTO sources VALUES(?)', (q,))
            rows = legacy.execute('SELECT id, q, title, url, status FROM notes').fetchall()
            for ident, q, title, url, status in rows:
                existing = db.execute('SELECT id FROM notes WHERE id=? LIMIT 1', (ident,)).fetchone()
                if existing:
                    if status == 'sent':
                        db.execute("UPDATE notes SET status='sent' WHERE id=?", (existing[0],))
                    continue
                db.execute('''INSERT OR IGNORE INTO notes
                              (id, q, title, url, status)
                              VALUES(?,?,?,?,?)''',
                           (ident, q, title, url, status))
    finally:
        legacy.close()

def record(db, cfg, q, rows, base=BASE):
    first = not db.execute('SELECT 1 FROM sources WHERE q=?',(q,)).fetchone()
    count = 0
    with db:
        for ident, title in rows:
            if any(x.casefold() in title.casefold() for x in cfg['exclude']):
                status = 'excluded'
            else:
                status = 'baseline' if first else 'pending'
            url = base + '/explore/' + ident
            added = db.execute('INSERT OR IGNORE INTO notes(id,q,title,url,status) VALUES(?,?,?,?,?)',
                               (ident,q,title,url,status)).rowcount
            count += added
        db.execute('INSERT OR IGNORE INTO sources VALUES(?)',(q,))
    say(f"{q} | 读取 {len(rows)} 条，首次见到 {count} 条" + ('，首次建档不通知' if first else ''))

def analyze_note(db, provider, ident, title, load_body=None):
    if provider is None:
        return None
    cached = db.execute(
        'SELECT provider, model, result FROM note_analysis WHERE note_id=?', (ident,)
    ).fetchone()
    if cached and cached[0] == provider.provider_name and cached[1] == provider.model_name:
        try:
            result = AnalysisResult.from_dict(json.loads(cached[2]))
            if not load_body or result.metadata.get('source') == 'post_body_v1':
                return result
        except (TypeError, ValueError, json.JSONDecodeError):
            pass
    check_available = getattr(provider, 'check_available', None)
    if check_available:
        try:
            check_available()
        except (OSError, URLError) as err:
            say('AI 服务不可用，使用标题和原帖链接 | ' + type(err).__name__, logging.WARNING)
            return None
    content = load_body() if load_body else ''
    try:
        result = provider.analyze(title, content) if content else provider.analyze(title)
    except Exception as err:
        log_error('AI 分析失败 | ' + type(err).__name__)
        return None
    if load_body and not content:
        return result
    payload = result.to_dict()
    if content:
        payload['metadata']['source'] = 'post_body_v1'
    with db:
        db.execute(
            '''INSERT OR REPLACE INTO note_analysis(note_id, provider, model, result)
               VALUES(?,?,?,?)''',
            (ident, provider.provider_name, provider.model_name,
             json.dumps(payload, ensure_ascii=False)),
        )
    return result


def send_queued_note(db, ident, key, title, body, url):
    for attempt in range(len(RETRY_DELAYS) + 1):
        with db:
            claimed = db.execute(
                "UPDATE notes SET status='sending' WHERE id=? AND status='pending'", (ident,)
            ).rowcount
        if not claimed:
            return True
        try:
            sent = notify(key, title, body, url, queued=True)
        except BarkRetryableError as err:
            with db:
                db.execute("UPDATE notes SET status='pending' WHERE id=?", (ident,))
            if attempt == len(RETRY_DELAYS):
                return False
            delay = RETRY_DELAYS[attempt]
            say(f'{err}，{delay} 秒后重试 | {ident}', logging.WARNING)
            time.sleep(delay)
            continue
        except BarkUncertainError as err:
            with db:
                db.execute("UPDATE notes SET status='uncertain' WHERE id=?", (ident,))
            log_error(f'{err}，请在手机上核对 | {url}')
            return True
        with db:
            db.execute("UPDATE notes SET status=? WHERE id=?", ('sent' if sent else 'pending', ident))
        return sent


def deliver(db, key, cfg, provider=None, *, load_body=None):
    for ident,q,title,url in db.execute("SELECT id,q,title,url FROM notes WHERE status='pending' ORDER BY rowid").fetchall():
        url = post_detail_url(url)
        loader = None
        if load_body and getattr(provider, 'supports_post_body', False):
            loader = lambda: load_body(url)
        result = analyze_note(db, provider, ident, title, loader)
        body = title if result is None else title + ' | ' + result.summary(cfg['budget'])
        if not send_queued_note(db, ident, key, '新发现 · '+q, body, url):
            return False
    return True

def guard(page):
    text = page.locator('body').inner_text(timeout=5000)
    if re.search('扫码登录|登录后查看|登录后搜索|请先登录|安全验证|完成验证|访问频繁|访问异常|滑块验证|请登录后',text) or \
       page.locator('.login-container:visible, .login-modal:visible, iframe[src*="captcha"]:visible').count():
        raise ValueError('请检查登录、验证码或访问限制')


def post_detail_url(url):
    parsed = urlsplit(url)
    match = re.fullmatch(r'/zh/explore/([a-fA-F0-9]{24})/?', parsed.path)
    if parsed.hostname in {'rednote.com', 'www.rednote.com'} and match:
        return f'https://www.rednote.com/zh/search_result/{match[1]}'
    return url


def read_post_body(context, url):
    url = post_detail_url(url)
    target = urlsplit(url)
    hosts = {'xiaohongshu.com', 'www.xiaohongshu.com', 'rednote.com', 'www.rednote.com'}
    if target.scheme != 'https' or target.hostname not in hosts or not re.fullmatch(
        r'/(?:zh/)?(?:explore|search_result)/[a-fA-F0-9]{24}/?', target.path
    ):
        say('帖子正文未读取，使用标题分析', logging.WARNING)
        return ''

    detail = context.new_page()
    try:
        response = detail.goto(url, wait_until='domcontentloaded', timeout=15000)
        if response and response.status in (401, 403, 429):
            raise ValueError('帖子访问受限，请检查登录或验证')
        actual = urlsplit(detail.url)
        if (actual.hostname or '').removeprefix('www.') != target.hostname.removeprefix('www.'):
            raise ValueError('帖子页面跳转，访问受限，请检查登录状态')
        guard(detail)
        if actual.path.rstrip('/').split('/')[-1] == target.path.rstrip('/').split('/')[-1]:
            body = detail.locator(
                '#detail-desc:visible, .note-content .desc:visible, [data-testid="note-desc"]:visible'
            ).first
            try:
                content = body.inner_text(timeout=6000).strip()
            except BrowserTimeout:
                guard(detail)
            else:
                guard(detail)
                if content:
                    return content[:12000]
        say('帖子正文未读取，使用标题分析', logging.WARNING)
        return ''
    except BrowserTimeout:
        say('帖子正文读取超时，使用标题分析', logging.WARNING)
        return ''
    finally:
        if not detail.is_closed():
            detail.close()

def _is_selected(locator):
    return bool(locator.evaluate("""el => {
      let current = el;
      for (let i = 0; current && i < 3; i += 1, current = current.parentElement) {
        if (current.getAttribute('aria-selected') === 'true' ||
            current.getAttribute('aria-checked') === 'true' ||
            current.getAttribute('aria-pressed') === 'true' ||
            current.getAttribute('aria-current') === 'true' ||
            current.getAttribute('data-selected') === 'true' ||
            current.getAttribute('data-active') === 'true' ||
            current.getAttribute('data-checked') === 'true') return true;
        const cls = current.getAttribute('class') || '';
        if (/(^|[\\s_-])(active|selected|current)([\\s_-]|$)/i.test(cls)) return true;
      }
      return false;
    }"""))

def _latest_is_selected(page):
    options = page.get_by_text(re.compile(r'^最新(?:发布|更新)?$'))
    for index in range(options.count()):
        candidate = options.nth(index)
        try:
            if candidate.is_visible() and _is_selected(candidate):
                return True
        except Exception:
            continue
    return False

def latest_controls_snapshot(page):
    try:
        return page.evaluate("""() => {
          const exact = [...document.querySelectorAll('*')]
            .filter(element => (element.innerText || '').trim().match(/^最新(?:发布|更新)?$/))
            .slice(0, 20)
            .map(element => {
              const style = getComputedStyle(element);
              return {
                tag: element.tagName,
                cls: String(element.className || ''),
                role: element.getAttribute('role'),
                ariaPressed: element.getAttribute('aria-pressed'),
                ariaSelected: element.getAttribute('aria-selected'),
                ariaChecked: element.getAttribute('aria-checked'),
                dataSelected: element.getAttribute('data-selected'),
                dataActive: element.getAttribute('data-active'),
                dataChecked: element.getAttribute('data-checked'),
                visible: !!(element.offsetWidth || element.offsetHeight || element.getClientRects().length),
                color: style.color,
                background: style.backgroundColor,
                parentClasses: [element.parentElement, element.parentElement?.parentElement]
                  .filter(Boolean).map(parent => String(parent.className || '')).slice(0, 2),
                html: element.outerHTML.slice(0, 800)
              };
            });
          const filters = [...document.querySelectorAll('.filter,[class*="filter"]')]
            .filter(element => element.offsetWidth || element.offsetHeight || element.getClientRects().length)
            .slice(0, 10)
            .map(element => ({cls: String(element.className || ''), text: (element.innerText || '').trim().slice(0, 120), html: element.outerHTML.slice(0, 500)}));
          return {exact, filters};
        }""")
    except Exception as exc:
        return {'diagnostic_error': type(exc).__name__}

def describe_latest_controls(page):
    return json.dumps(
        latest_controls_snapshot(page),
        ensure_ascii=False,
        separators=(',', ':'),
        default=lambda value: f'<{type(value).__name__}>'
    )

def _visible_locator(locator):
    for index in range(locator.count()):
        candidate = locator.nth(index)
        if candidate.is_visible() and _is_actionable(candidate):
            return candidate
    return None

def _is_actionable(locator):
    try:
        return bool(locator.evaluate("""el => {
          let current = el;
          for (let index = 0; current && index < 4; index += 1, current = current.parentElement) {
            const style = getComputedStyle(current);
            const rect = current.getBoundingClientRect();
            if (style.display === 'none' || style.visibility === 'hidden' ||
                style.pointerEvents === 'none' || Number.parseFloat(style.opacity || '1') < 0.1 ||
                rect.width === 0 || rect.height === 0) return false;
          }
          return true;
        }"""))
    except Exception:
        return False

def _wait_visible(locator, timeout=4000):
    try:
        locator.first.wait_for(state='visible', timeout=timeout)
    except Exception:
        return None
    return _visible_locator(locator)


def _activate_latest_option(page, option):
    tags = page.locator('.tags').filter(has_text=re.compile(r'^\s*最新(?:发布|更新)?\s*$'))
    tag = _visible_locator(tags)
    if tag is not None:
        option = tag
    option.evaluate('el => el.click()')
    try:
        selected = _is_selected(option)
    except Exception:
        selected = False
    selected = selected or _latest_is_selected(page)
    if not selected:
        page.wait_for_timeout(250)
        try:
            selected = _is_selected(option) or _latest_is_selected(page)
        except Exception:
            selected = _latest_is_selected(page)
    if not selected:
        say('最新控件诊断 | ' + describe_latest_controls(page), logging.WARNING)
        raise ValueError('点击“最新”后未确认选中状态，暂停以避免错误建档')
    say('排序已确认 | 最新')
    page.mouse.move(5,5)
    page.wait_for_timeout(2500)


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
    _activate_latest_option(page, option)

def page_structure_snapshot(page):
    try:
        return page.evaluate("""() => {
          const selectors = [
            'section.note-item', '.note-item', '[data-testid="note-item"]',
            'article', '[class*="note"]', '[class*="card"]',
            'a[href*="/explore/"]', 'a[href*="/search_result/"]'
          ];
          const links = [...document.querySelectorAll('a[href*="/explore/"],a[href*="/search_result/"]')]
            .slice(0, 10).map(link => ({
              path: new URL(link.href, location.href).pathname,
              parentClasses: [link.parentElement, link.parentElement?.parentElement]
                .filter(Boolean).map(parent => String(parent.className || '')).slice(0, 2)
            }));
          const classSamples = [...document.querySelectorAll('[class]')]
            .map(element => String(element.className || ''))
            .filter(value => /note|card|feed|search|item/i.test(value))
            .slice(0, 20);
          const cardFields = [...document.querySelectorAll('section.note-item,.note-item')]
            .slice(0, 3).map(card => [...card.querySelectorAll('[class]')]
              .filter(element => !(element.children && element.children.length))
              .slice(0, 20)
              .map(element => ({tag: element.tagName, cls: String(element.className || ''), textLength: (element.innerText || '').trim().length})));
          const bodyText = document.body?.innerText || '';
          return {
            url: location.href,
            title: document.title,
            counts: Object.fromEntries(selectors.map(selector => [selector, document.querySelectorAll(selector).length])),
            links,
            classSamples,
            cardFields,
            bodyFlags: ['登录', '扫码', '验证', '访问频繁', '没有找到'].filter(flag => bodyText.includes(flag))
          };
        }""")
    except Exception as exc:
        return {'diagnostic_error': type(exc).__name__}

def describe_page_structure(page):
    return json.dumps(
        page_structure_snapshot(page),
        ensure_ascii=False,
        separators=(',', ':'),
        default=lambda value: f'<{type(value).__name__}>'
    )

def extract(page, base=BASE):
    cards = page.locator('section.note-item, .note-item, [data-testid="note-item"]')
    try:
        cards.first.wait_for(state='visible',timeout=10000)
    except Exception as exc:
        say('页面结构诊断 | ' + describe_page_structure(page), logging.WARNING)
        raise ValueError('没有读到笔记卡片，请检查登录状态、访问限制或网页布局') from exc
    data = cards.evaluate_all("""cards => cards.map(c => [
      c.querySelector('a[href*="/explore/"],a[href*="/search_result/"]')?.href,
      c.querySelector('.title, .note-title')?.innerText || c.querySelector('img')?.alt
    ])""")
    hostname = urlsplit(base).hostname or ''
    allowed_hosts = {hostname}
    if hostname.startswith('www.'):
        allowed_hosts.add(hostname[4:])
    result = {}
    base_path = urlsplit(base).path.rstrip('/')
    path_pattern = re.compile(
        rf'{re.escape(base_path)}/(?:explore|search_result)/([a-fA-F0-9]{{24}})/?'
        if base_path else r'/(?:explore|search_result)/([a-fA-F0-9]{24})/?'
    )
    for url,title in data:
        u = urlsplit(url or '')
        match = path_pattern.fullmatch(u.path)
        if match and u.hostname in allowed_hosts and title and title.strip():
            result[match[1]] = ' '.join(title.split())[:180]
    if not result:
        say('页面结构诊断 | ' + describe_page_structure(page), logging.WARNING)
        raise ValueError('没有读到有效标题和链接，请检查登录状态、访问限制或网页布局')
    return list(result.items())

def adapter_for_base(base):
    for region_key, _, region_base, _ in ACCOUNT_REGIONS.values():
        if region_base == base:
            return create_site_adapter(region_key)
    raise ValueError('不支持的站点入口：' + str(base))


def scan(page, q, cfg, base=BASE):
    return MonitorFacade(adapter_for_base(base)).scan(page, q, cfg)

def main():
    DATA.mkdir(parents=True,exist_ok=True)
    configure_logging()
    cfg = json.loads((ROOT/'config.json').read_text(encoding='utf-8-sig'))
    poll_interval_bounds(cfg)
    region_key, region_name, base, profile_name = select_region()
    adapter = create_site_adapter(region_key)
    cfg = prepare_config_for_adapter(adapter, cfg)
    if cfg is None:
        say(f'监控未启动 | {adapter.region_name}未选择默认顺序')
        return
    cfg['keywords'] = select_keywords(cfg.get('keywords') or [])
    facade = MonitorFacade(adapter)
    db = sqlite3.connect(DATA / 'history.db')
    init(db)
    merge_legacy_history(db, DATA / 'history-overseas.db')
    unconfirmed = db.execute("SELECT COUNT(*) FROM notes WHERE status IN ('sending','uncertain')").fetchone()[0]
    if unconfirmed:
        say(f'有 {unconfirmed} 条 Bark 提醒的送达状态待核对，详情见日志', logging.WARNING)
    analysis_provider = create_analysis_provider(cfg.get('analysis'))
    if analysis_provider:
        say(f'内容分析已启用 | Provider {analysis_provider.provider_name} | 模型 {analysis_provider.model_name}')
    profile_dir = DATA / profile_name
    say(f'监控启动 | 账号区域 {adapter.region_name} | 入口 {adapter.base_url} | 浏览器目录 {profile_dir}')
    say('本次搜索词 | ' + '、'.join(cfg['keywords']))
    print('BayRent 租房监控 | 数据目录', DATA)
    print('启用 Bark 后会把标题、关键词、AI 摘要和公开链接发给 api.day.app。直接回车只用本地提示音和日志。')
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
        ctx = pw.chromium.launch_persistent_context(str(profile_dir),headless=False)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            load_body = lambda url: read_post_body(ctx, url)
            page.goto(adapter.explore_url(),wait_until='commit',timeout=60000)
            input('在弹出的浏览器完成登录，再回这里按回车。运行时请勿操作此窗口。')
            retry_attempt = 0
            while True:
                try:
                    say('监控开始检查')
                    if not deliver(db,key,cfg,analysis_provider,load_body=load_body):
                        raise ValueError('推送失败，待发送记录已保留')
                    for q in cfg['keywords']:
                        rows = facade.scan(page,q,cfg)
                        record(db,cfg,q,rows,adapter.base_url)
                        if not deliver(db,key,cfg,analysis_provider,load_body=load_body):
                            raise ValueError('推送失败，待发送记录已保留')
                    retry_attempt = 0
                    delay_minutes = choose_poll_delay_minutes(cfg)
                    say(f"本轮完成，预计 {delay_minutes} 分钟后继续。Ctrl+C 停止")
                    time.sleep(delay_minutes * 60)
                except Exception as err:
                    reason = describe_error(err)
                    log_error('监控暂停原因 | ' + reason)
                    if page.is_closed():
                        break
                    if can_auto_retry(err) and retry_attempt < len(RETRY_DELAYS):
                        delay = RETRY_DELAYS[retry_attempt]
                        retry_attempt += 1
                        say(f'将在 {delay} 秒后自动重试（第 {retry_attempt}/{len(RETRY_DELAYS)} 次），不会建立本轮记录', logging.WARNING)
                        time.sleep(delay)
                        continue
                    notify(key, 'BayRent 已暂停', reason + '，请查看电脑', level=logging.ERROR)
                    input('处理完毕按回车重新检查，或 Ctrl+C 退出。访问受限请停止。')
                    retry_attempt = 0
        finally:
            ctx.close()

if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        say('监控已停止')
