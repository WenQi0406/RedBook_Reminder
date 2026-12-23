import unittest
import tempfile
import logging
from unittest.mock import patch
from monitor import *

class Local(unittest.TestCase):
    def test_startup_keyword_uses_entered_city_and_listing_terms(self):
        from urllib.parse import parse_qs
        for query in ('LA 转租', '丹佛转租', '亚特兰大出租', 'London 1B1B for rent'):
            with self.subTest(query=query), patch('builtins.input', return_value=f'  {query}  '):
                defaults = ['湾区转租']
                self.assertEqual(select_keywords(defaults), [query])
                self.assertEqual(defaults, ['湾区转租'])
                for region in ('cn', 'overseas'):
                    adapter = create_site_adapter(region)
                    self.assertEqual(parse_qs(urlsplit(adapter.search_url(query)).query)['keyword'], [query])

    def test_startup_keyword_preserves_defaults_or_requires_input(self):
        with patch('builtins.input', return_value='  '):
            self.assertEqual(select_keywords(['湾区转租', 'LA出租']), ['湾区转租', 'LA出租'])
        with patch('builtins.input', side_effect=['', '丹佛出租']):
            self.assertEqual(select_keywords([]), ['丹佛出租'])

    def test_main_uses_session_keyword_for_search(self):
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config_path = root / 'config.json'
            config = {'keywords': ['湾区转租'], 'minutes': 5, 'budget': 2000, 'exclude': []}
            config_path.write_text(json.dumps(config), encoding='utf-8')
            with (
                patch('monitor.ROOT', root),
                patch('monitor.DATA', root),
                patch('monitor.configure_logging'),
                patch('monitor.sqlite3.connect', return_value=db),
                patch('monitor.sync_playwright'),
                patch('monitor.MonitorFacade.scan', side_effect=KeyboardInterrupt) as scan_page,
                patch('builtins.input', side_effect=['2', '丹佛出租', '', '']),
                self.assertRaises(KeyboardInterrupt),
            ):
                main()
            self.assertEqual(scan_page.call_args.args[1], '丹佛出租')
            self.assertEqual(json.loads(config_path.read_text(encoding='utf-8')), config)

    def test_mask_bark_key(self):
        self.assertEqual(mask_bark_key('abcdefghijk'), 'abc...hijk (11 chars)')
        self.assertEqual(mask_bark_key('12345678'), '123...5678 (8 chars)')

    def test_region_selection_and_site_urls(self):
        with patch('builtins.input', side_effect=['9', '2']):
            region_key, region_name, base, profile_name = select_region()
        self.assertEqual((region_key, region_name), ('overseas', '海外账号'))
        self.assertEqual(base, 'https://www.rednote.com/zh')
        self.assertEqual(profile_name, 'browser-overseas')

        db = sqlite3.connect(':memory:')
        init(db)
        record(db, {'exclude': [], 'budget': 2000}, '海外', [('a', '海外转租')], base)
        self.assertEqual(db.execute('SELECT url FROM notes').fetchone()[0],
                         'https://www.rednote.com/zh/explore/a')
        db.close()

    def test_site_adapter_factory_keeps_region_specific_routes(self):
        china = create_site_adapter('cn')
        overseas = create_site_adapter('overseas')
        self.assertIsInstance(china, ChinaSiteAdapter)
        self.assertIsInstance(overseas, OverseasSiteAdapter)
        self.assertEqual(china.search_url('湾区转租'),
                         'https://www.xiaohongshu.com/search_result?keyword=%E6%B9%BE%E5%8C%BA%E8%BD%AC%E7%A7%9F&source=web_search_result_notes')
        self.assertEqual(overseas.search_url('湾区转租'),
                         'https://www.rednote.com/zh/search_result?keyword=%E6%B9%BE%E5%8C%BA%E8%BD%AC%E7%A7%9F&source=web_search_result_notes')
        self.assertTrue(overseas.supports_latest)

    def test_search_navigation_normalization_is_recovered(self):
        class NavigationError(Exception):
            pass

        class Page:
            def __init__(self):
                self.url = ''
                self.loaded = False

            def goto(self, _url, **_):
                self.url = 'https://www.xiaohongshu.com/search_result/?keyword=湾区转租'
                raise NavigationError('interrupted by another navigation')

            def wait_for_load_state(self, state, timeout=None):
                self.loaded = state == 'domcontentloaded'

        page = Page()
        with patch('monitor.say') as announce:
            navigate_to_search(
                page,
                'https://www.xiaohongshu.com/search_result?keyword=%E6%B9%BE%E5%8C%BA%E8%BD%AC%E7%A7%9F&source=web_search_result_notes'
            )
        self.assertTrue(page.loaded)
        self.assertIn('搜索页 URL 已规范化', announce.call_args.args[0])
        self.assertEqual(announce.call_args.args[1], logging.WARNING)

    def test_search_navigation_does_not_hide_cross_site_redirect(self):
        class Page:
            url = 'https://www.rednote.com/zh/search_result/?keyword=湾区转租'

            def goto(self, _url, **_):
                raise RuntimeError('interrupted by another navigation')

        with self.assertRaises(RuntimeError):
            navigate_to_search(
                Page(),
                'https://www.xiaohongshu.com/search_result?keyword=%E6%B9%BE%E5%8C%BA%E8%BD%AC%E7%A7%9F'
            )

    def test_overseas_adapter_requires_real_latest_control(self):
        class EmptyLocator:
            @property
            def first(self):
                return self

            def wait_for(self, **_):
                raise TimeoutError()

            count = lambda self: 0

        class Page:
            def locator(self, selector):
                self.selector = selector
                return EmptyLocator()

            def get_by_text(self, _):
                return EmptyLocator()

        page = Page()
        with self.assertRaisesRegex(ValueError, '页面没有“最新”排序选项或筛选入口'):
            OverseasSiteAdapter().select_latest(page)
        self.assertIn('[class*="sort"]', page.selector)

    def test_facade_requires_explicit_opt_in_for_overseas_default_order(self):
        class Locator:
            def inner_text(self, timeout=None):
                return '已登录'

            def count(self):
                return 0

        class Page:
            def __init__(self):
                self.url = None

            def goto(self, url, **kwargs):
                self.url = url

            def wait_for_timeout(self, _):
                pass

            def locator(self, _):
                return Locator()

        class Adapter(OverseasSiteAdapter):
            supports_latest = False

            def extract(self, _):
                return [('a' * 24, '默认顺序帖子')]

        page = Page()
        with patch('monitor.say') as announce:
            rows = MonitorFacade(Adapter()).scan(page, '湾区转租', {'latest_required': False})
        self.assertEqual(rows, [('a' * 24, '默认顺序帖子')])
        self.assertIn('/search_result?keyword=', page.url)
        self.assertIn('latest_required=false', announce.call_args.args[0])

    def test_overseas_default_order_requires_startup_confirmation(self):
        cfg = {'latest_required': True, 'keywords': ['湾区转租']}
        class UnsupportedAdapter(OverseasSiteAdapter):
            supports_latest = False

        with patch('builtins.input', return_value='y'):
            accepted = prepare_config_for_adapter(UnsupportedAdapter(), cfg)
        self.assertIsNot(accepted, cfg)
        self.assertFalse(accepted['latest_required'])
        self.assertTrue(cfg['latest_required'])

        with patch('builtins.input', return_value='n'):
            self.assertIsNone(prepare_config_for_adapter(UnsupportedAdapter(), cfg))

    def test_auto_retry_only_for_transient_errors(self):
        self.assertTrue(can_auto_retry(ValueError('未能选择“最新”：页面没有排序入口')))
        self.assertTrue(can_auto_retry(TimeoutError('页面加载超时')))
        self.assertFalse(can_auto_retry(ValueError('请检查登录或验证码')))
        self.assertFalse(can_auto_retry(ValueError('推送失败，待发送记录已保留')))

    def test_poll_interval_uses_configured_random_bounds(self):
        cfg = {'minutes': 5, 'minutes_max': 20}
        with patch('monitor.random.randint', return_value=13) as randint:
            self.assertEqual(choose_poll_delay_minutes(cfg), 13)
        randint.assert_called_once_with(5, 20)

    def test_poll_interval_legacy_config_remains_fixed(self):
        self.assertEqual(poll_interval_bounds({'minutes': 5}), (5, 5))
        with patch('monitor.random.randint', return_value=5) as randint:
            self.assertEqual(choose_poll_delay_minutes({'minutes': 5}), 5)
        randint.assert_called_once_with(5, 5)

    def test_poll_interval_rejects_invalid_bounds(self):
        with self.assertRaises(ValueError):
            poll_interval_bounds({'minutes': 0, 'minutes_max': 20})
        with self.assertRaises(ValueError):
            poll_interval_bounds({'minutes': 20, 'minutes_max': 5})

    def test_error_log_keeps_latest_200_records(self):
        with tempfile.TemporaryDirectory() as folder:
            error_log = Path(folder) / 'log' / 'errors.log'
            with patch('monitor.LOG_DIR', error_log.parent), patch('monitor.ERROR_LOG', error_log):
                for index in range(205):
                    append_error_record(f'error-{index}')
                records = error_log.read_text(encoding='utf-8').splitlines()
            self.assertEqual(len(records), 200)
            self.assertIn('error-5', records[0])
            self.assertIn('error-204', records[-1])

    def test_activity_log_records_status(self):
        with tempfile.TemporaryDirectory() as folder:
            activity_log = Path(folder) / 'log' / 'activity.log'
            try:
                with patch('monitor.LOG_DIR', activity_log.parent), patch('monitor.ACTIVITY_LOG', activity_log):
                    configure_logging()
                    say('status-test')
                    for handler in LOGGER.handlers:
                        handler.flush()
                    content = activity_log.read_text(encoding='utf-8')
            finally:
                for handler in list(LOGGER.handlers):
                    LOGGER.removeHandler(handler)
                    handler.close()
            self.assertIn('status-test', content)

    def test_activity_log_uses_appropriate_severity(self):
        with tempfile.TemporaryDirectory() as folder:
            activity_log = Path(folder) / 'log' / 'activity.log'
            try:
                with patch('monitor.LOG_DIR', activity_log.parent), patch('monitor.ACTIVITY_LOG', activity_log):
                    configure_logging()
                    say('normal-status')
                    say('retry-status', logging.WARNING)
                    log_error('error-status')
                    for handler in LOGGER.handlers:
                        handler.flush()
                    lines = activity_log.read_text(encoding='utf-8').splitlines()
            finally:
                for handler in list(LOGGER.handlers):
                    LOGGER.removeHandler(handler)
                    handler.close()
            self.assertTrue(any('INFO normal-status' in line for line in lines))
            self.assertTrue(any('WARNING retry-status' in line for line in lines))
            self.assertTrue(any('ERROR error-status' in line for line in lines))

    def test_log_error_writes_activity_and_error_logs(self):
        with tempfile.TemporaryDirectory() as folder:
            activity_log = Path(folder) / 'log' / 'activity.log'
            error_log = Path(folder) / 'log' / 'errors.log'
            try:
                with patch('monitor.LOG_DIR', activity_log.parent), \
                     patch('monitor.ACTIVITY_LOG', activity_log), \
                     patch('monitor.ERROR_LOG', error_log):
                    configure_logging()
                    log_error('integration-error')
                    for handler in LOGGER.handlers:
                        handler.flush()
                    activity = activity_log.read_text(encoding='utf-8')
                    errors = error_log.read_text(encoding='utf-8')
            finally:
                for handler in list(LOGGER.handlers):
                    LOGGER.removeHandler(handler)
                    handler.close()
            self.assertIn('integration-error', activity)
            self.assertIn('integration-error', errors)

    def test_error_reason_keeps_details(self):
        class Error(Exception):
            pass
        self.assertEqual(describe_error(Error('Page.goto: Timeout 45000ms exceeded.')),
                         'Error: Page.goto: Timeout 45000ms exceeded.')

    def test_queue(self):
        db=sqlite3.connect(':memory:')
        init(db)
        cfg={'exclude':['求租'],'budget':2000}
        class Provider:
            provider_name = 'test'
            model_name = 'test-model'

            def analyze(self, _title):
                return AnalysisResult.from_payload({
                    'rent': {'amount': 1950, 'currency': 'USD', 'period': 'monthly', 'status': 'explicit', 'evidence': '$1,950'},
                    'pets': {'status': 'unknown', 'evidence': ''},
                    'cooking': {'status': 'unknown', 'evidence': ''},
                    'laundry': {'status': 'unknown', 'evidence': ''},
                })

        provider = Provider()
        record(db,cfg,'湾区',[('1','Sunnyvale')])
        record(db,cfg,'南湾',[('1','Sunnyvale')])
        rows=[('1','Sunnyvale'),('2','求租'),('3','转租 $1,950')]
        record(db,cfg,'湾区',rows)
        record(db,cfg,'南湾',rows)
        with patch('monitor.notify',side_effect=[False,True]) as send:
            self.assertFalse(deliver(db,'mock',cfg,provider))
            self.assertTrue(deliver(db,'mock',cfg,provider))
            self.assertTrue(deliver(db,'mock',cfg,provider))
            self.assertEqual(send.call_count,2)
            self.assertIn('预算内',send.call_args.args[2])
        self.assertEqual(list(db.execute('SELECT status FROM notes ORDER BY id')),[('baseline',),('excluded',),('sent',)])
        db.close()

    def test_analyze_note_caches_by_note_and_provider(self):
        db = sqlite3.connect(':memory:')
        init(db)
        class Provider:
            provider_name = 'test'
            model_name = 'model-a'
            calls = 0

            def analyze(self, _title):
                self.calls += 1
                return AnalysisResult.from_payload({
                    'rent': {'amount': 1800, 'currency': 'USD', 'period': 'monthly', 'status': 'explicit', 'evidence': '$1,800'},
                    'pets': {'status': 'unknown', 'evidence': ''},
                    'cooking': {'status': 'unknown', 'evidence': ''},
                    'laundry': {'status': 'unknown', 'evidence': ''},
                })

        provider = Provider()
        first = analyze_note(db, provider, 'note-1', '标题')
        second = analyze_note(db, provider, 'note-1', '标题')
        self.assertEqual(provider.calls, 1)
        self.assertEqual(first, second)
        self.assertEqual(second.rent_amount, 1800)
        self.assertEqual(db.execute('SELECT COUNT(*) FROM note_analysis').fetchone()[0], 1)
        db.close()

    def test_delivery_reads_body_and_replaces_old_title_cache(self):
        from unittest.mock import Mock
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        init(db)
        provider = Mock(provider_name='ollama', model_name='test', supports_post_body=True)
        provider.analyze.return_value = AnalysisResult()
        title = '2B2B 转租'
        body = '整套 $3,600/月，2027年2月1日可入住。'
        record(db, {'exclude': []}, '湾区', [])
        record(db, {'exclude': []}, '湾区', [('a' * 24, title)], 'https://www.rednote.com/zh')
        url = 'https://www.rednote.com/zh/search_result/' + 'a' * 24
        analyze_note(db, provider, 'a' * 24, title)
        loader = Mock(return_value=body)
        with patch('monitor.notify', side_effect=[False, True]) as notify_post:
            self.assertFalse(deliver(db, '', {'budget': 2000}, provider, load_body=loader))
            self.assertTrue(deliver(db, '', {'budget': 2000}, provider, load_body=loader))
        loader.assert_called_once_with(url)
        provider.analyze.assert_called_with(title, body)
        self.assertEqual(notify_post.call_args.args[3], url)
        self.assertEqual(provider.analyze.call_count, 2)

    def test_ollama_offline_delivers_title_and_link_without_opening_post(self):
        from unittest.mock import Mock
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        init(db)
        cfg = {'exclude': [], 'budget': 2000}
        record(db, cfg, 'test', [])
        title = 'Synthetic studio listing'
        record(db, cfg, 'test', [('a' * 24, title)])
        load_body = Mock()
        provider = create_analysis_provider({'enabled': True, 'provider': 'ollama'})
        with patch('analysis.urlopen', side_effect=ConnectionRefusedError), patch(
            'monitor.notify', return_value=True
        ) as notify_post:
            self.assertTrue(deliver(db, '', cfg, provider, load_body=load_body))
        self.assertEqual(notify_post.call_args.args[2:], (title, BASE + '/explore/' + 'a' * 24))
        load_body.assert_not_called()
        self.assertEqual(db.execute('SELECT status FROM notes').fetchone()[0], 'sent')
        self.assertEqual(db.execute('SELECT COUNT(*) FROM note_analysis').fetchone()[0], 0)

    def test_bark_retries_refused_connection_without_repeating_sent_posts(self):
        from io import BytesIO
        from urllib.error import URLError
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        init(db)
        cfg = {'exclude': [], 'budget': 2000}
        record(db, cfg, 'test', [])
        record(db, cfg, 'test', [('a' * 24, 'First listing'), ('b' * 24, 'Second listing')])
        replies = [
            BytesIO(b'{"code":200}'),
            URLError(ConnectionRefusedError()),
            BytesIO(b'{"code":200}'),
        ]
        with patch('monitor.urlopen', side_effect=replies) as request, patch(
            'monitor.time.sleep'
        ) as sleep, patch('monitor.announce'):
            self.assertTrue(deliver(db, 'fake', cfg))
            self.assertTrue(deliver(db, 'fake', cfg))
        sleep.assert_called_once_with(30)
        urls = [json.loads(call.args[0].data)['url'] for call in request.call_args_list]
        self.assertEqual(urls, [BASE + '/explore/' + char * 24 for char in 'abb'])
        self.assertEqual(db.execute('SELECT status FROM notes ORDER BY id').fetchall(), [('sent',), ('sent',)])

    def test_bark_timeout_is_not_resent_after_reopening_database(self):
        cfg = {'exclude': [], 'budget': 2000}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'test-history.db'
            db = sqlite3.connect(path)
            init(db)
            record(db, cfg, 'test', [])
            record(db, cfg, 'test', [('a' * 24, 'Synthetic listing')])
            with patch('monitor.urlopen', side_effect=TimeoutError) as request, patch('monitor.announce'):
                self.assertTrue(deliver(db, 'fake', cfg))
                db.close()
                db = sqlite3.connect(path)
                self.assertTrue(deliver(db, 'fake', cfg))
                request.assert_called_once()
                self.assertEqual(db.execute('SELECT status FROM notes').fetchone()[0], 'uncertain')
                db.close()

    def test_bark_exhausted_retries_keep_note_pending(self):
        from io import BytesIO
        from urllib.error import URLError
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        init(db)
        cfg = {'exclude': [], 'budget': 2000}
        record(db, cfg, 'test', [])
        record(db, cfg, 'test', [('a' * 24, 'Synthetic listing')])
        with patch('monitor.urlopen', side_effect=URLError(ConnectionRefusedError())) as request, patch(
            'monitor.time.sleep'
        ) as sleep:
            self.assertFalse(deliver(db, 'fake', cfg))
        self.assertEqual(request.call_count, 4)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [30, 60, 120])
        self.assertEqual(db.execute('SELECT status FROM notes').fetchone()[0], 'pending')
        with patch('monitor.urlopen', return_value=BytesIO(b'{"code":200}')), patch('monitor.announce'):
            self.assertTrue(deliver(db, 'fake', cfg))
        self.assertEqual(db.execute('SELECT status FROM notes').fetchone()[0], 'sent')

    def test_id_dedup_across_accounts(self):
        db = sqlite3.connect(':memory:')
        init(db)
        cfg = {'exclude': [], 'budget': 2000}
        record(db, cfg, '湾区', [('same-id', '中国标题')], 'https://www.xiaohongshu.com')
        record(db, cfg, '海外', [('same-id', '海外标题')], 'https://www.rednote.com/zh')
        notes = db.execute('SELECT id, url FROM notes').fetchall()
        self.assertEqual(notes, [('same-id', 'https://www.xiaohongshu.com/explore/same-id')])
        record(db, cfg, '海外', [('different-id', '同标题但不同帖子')], 'https://www.rednote.com/zh')
        self.assertEqual(db.execute('SELECT COUNT(*) FROM notes').fetchone()[0], 2)
        self.assertEqual(db.execute('SELECT COUNT(*) FROM sources').fetchone()[0], 2)
        db.close()

    def test_cards(self):
        from unittest.mock import MagicMock
        page=MagicMock()
        page.locator.return_value.inner_text.return_value='扫码登录'
        with self.assertRaises(ValueError):
            guard(page)
        ident='a'*24
        page.locator.return_value.evaluate_all.return_value=[
            [BASE+'/explore/'+ident+'?secret=a','转租'],
            ['https://example.com/explore/'+ident,'其他']]
        self.assertEqual(extract(page),[(ident,'转租')])
        page.locator.return_value.evaluate_all.return_value=[]
        with self.assertRaises(ValueError):
            extract(page)

    def test_overseas_cards_accept_locale_prefixed_search_result(self):
        from unittest.mock import MagicMock
        page = MagicMock()
        ident = 'b' * 24
        page.locator.return_value.evaluate_all.return_value = [[
            f'https://www.rednote.com/zh/search_result/{ident}?xsec_token=public',
            '海外转租'
        ]]
        self.assertEqual(
            extract(page, 'https://www.rednote.com/zh'),
            [(ident, '海外转租')]
        )

    def test_missing_cards_is_visible(self):
        from unittest.mock import MagicMock
        page=MagicMock()
        page.locator.return_value.first.wait_for.side_effect = TimeoutError()
        with self.assertRaisesRegex(ValueError,'没有读到笔记卡片'):
            extract(page)

    @unittest.skipUnless(os.getenv("TEST_BROWSER") or os.name=="nt","Windows browser test")
    def test_browser(self):
        with sync_playwright() as p:
            browser=p.chromium.launch(executable_path=os.getenv('TEST_BROWSER') or None)
            page=browser.new_page()
            page.set_content('''<button onmouseover="document.querySelector('span').hidden=false">筛选</button>
            <span hidden aria-selected="false" onclick="this.setAttribute('aria-selected','true'); document.title='ok'">最新</span>
            <section class="note-item"><a href="https://www.xiaohongshu.com/search_result/0123456789abcdef01234567?test=1"><b class="title">转租</b></a></section>''')
            guard(page)
            latest(page)
            self.assertEqual(page.title(),'ok')
            self.assertEqual(extract(page),[('0123456789abcdef01234567','转租')])
            page.set_content('''<span aria-selected="false" onclick="this.setAttribute('aria-selected','true')">最新发布</span>''')
            latest(page)
            page.set_content('''<button aria-pressed="false" onclick="this.setAttribute('aria-pressed','true')">最新</button>''')
            latest(page)
            page.set_content('''<button onmouseover="setTimeout(() => document.querySelector('span').hidden=false, 250)">筛选</button>
            <span hidden aria-selected="false" onclick="this.setAttribute('aria-selected','true')">最新</span>''')
            latest(page)
            page.set_content('''<button onclick="document.querySelector('span').hidden=false">排序</button>
            <span hidden aria-selected="false" onclick="this.setAttribute('aria-selected','true')">最新</span>''')
            latest(page)
            page.set_content('''<div class="filter" hidden onmouseover="if (event.target === this) document.querySelector('.tags').hidden=false"><span>筛选</span></div>
            <div class="tags" hidden onclick="this.classList.add('active')"><span>最新</span></div>
            <script>setTimeout(() => document.querySelector('.filter').hidden = false, 250)</script>''')
            latest(page)
            page.set_content('''<div class="filter" onmouseover="if (event.target === this) document.querySelector('.tags').hidden=false"><span>筛选</span></div>
            <div class="tags" hidden onclick="this.classList.add('active')"><span>最新</span></div>''')
            latest(page)
            page.set_content('''<button onmouseover="document.querySelector('span').hidden=false">筛选</button>
            <span hidden>最新</span>''')
            with self.assertRaises(ValueError):
                latest(page)
            page.set_content('安全验证')
            with self.assertRaises(ValueError):
                guard(page)
            browser.close()

if __name__=='__main__':
    unittest.main()
