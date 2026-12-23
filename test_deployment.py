from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parent


class DeploymentScriptTests(unittest.TestCase):
    def test_setup_cmd_bootstraps_python_playwright_and_ollama(self):
        content = (ROOT / 'setup.cmd').read_text(encoding='utf-8')
        for expected in (
            '-m venv',
            'pip install -r requirements.txt',
            'playwright install chromium',
            'setup_ollama.ps1',
            'analysis.enabled',
        ):
            self.assertIn(expected, content)

    def test_ollama_script_uses_local_http_endpoint_and_optional_model(self):
        content = (ROOT / 'setup_ollama.ps1').read_text(encoding='utf-8')
        self.assertIn('http://127.0.0.1:11434', content)
        self.assertIn('https://ollama.com/install.ps1', content)
        self.assertIn('[switch]$PullModel', content)
        self.assertNotIn('Bark', content)

    def test_deployment_docs_are_bilingual_and_explain_localhost(self):
        content = (ROOT / 'docs' / 'DEPLOYMENT.md').read_text(encoding='utf-8')
        self.assertTrue(content.index('## Windows one-click setup') < content.index('# BayRent 部署说明'))
        self.assertIn('127.0.0.1:11434', content)
        self.assertIn('不需要 HTTPS', content)


if __name__ == '__main__':
    unittest.main()
