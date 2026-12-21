import unittest
from unittest.mock import patch
from monitor import *

class Local(unittest.TestCase):
    def test_mask_bark_key(self):
        self.assertEqual(mask_bark_key('abcdefghijk'), 'abc...hijk (11 chars)')
        self.assertEqual(mask_bark_key('12345678'), '123...5678 (8 chars)')

    def test_auto_retry_only_for_transient_errors(self):
        self.assertTrue(can_auto_retry(ValueError('未能选择“最新”：页面没有排序入口')))
        self.assertTrue(can_auto_retry(TimeoutError('页面加载超时')))
        self.assertFalse(can_auto_retry(ValueError('请检查登录或验证码')))
        self.assertFalse(can_auto_retry(ValueError('推送失败，待发送记录已保留')))

    def test_error_reason_keeps_details(self):
        class Error(Exception):
            pass
        self.assertEqual(describe_error(Error('Page.goto: Timeout 45000ms exceeded.')),
                         'Error: Page.goto: Timeout 45000ms exceeded.')

    def test_queue(self):
        db=sqlite3.connect(':memory:')
        init(db)
        cfg={'exclude':['求租'],'budget':2000}
        record(db,cfg,'湾区',[('1','Sunnyvale')])
        record(db,cfg,'南湾',[('1','Sunnyvale')])
        rows=[('1','Sunnyvale'),('2','求租'),('3','转租 $1,950')]
        record(db,cfg,'湾区',rows)
        record(db,cfg,'南湾',rows)
        with patch('monitor.notify',side_effect=[False,True]) as send:
            self.assertFalse(deliver(db,'mock',cfg))
            self.assertTrue(deliver(db,'mock',cfg))
            self.assertTrue(deliver(db,'mock',cfg))
            self.assertEqual(send.call_count,2)
            self.assertIn('预算内',send.call_args.args[2])
        self.assertEqual(list(db.execute('SELECT status FROM notes ORDER BY id')),[('baseline',),('excluded',),('sent',)])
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
