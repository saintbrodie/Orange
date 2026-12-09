import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.core import access, oidc
class AdminReleasePolishTests(unittest.TestCase):
 def test_provider_ui(self):
  r=Path(__file__).resolve().parents[1]; h=(r/'static/admin.html').read_text(encoding='utf-8'); j=(r/'static/admin.js').read_text(encoding='utf-8')
  self.assertIn('OpenAI-compatible — Ollama, LM Studio, llama.cpp',h); self.assertNotIn('Ollama (Native)',h); self.assertIn("if (activeValue === '__custom__') activeValue = '';",j); self.assertIn("const legacyOllamaProvider = llm.provider === 'ollama';",j)
 def test_runtime_flat(self):
  j=(Path(__file__).resolve().parents[1]/'static/managed-comfyui.js').read_text(encoding='utf-8'); self.assertIn('hidden mt-5 border-t border-zinc-800/70 pt-5',j)
 def test_canceled_is_history_only(self):
  j=(Path(__file__).resolve().parents[1]/'static/workflow-pack-library.js').read_text(encoding='utf-8'); self.assertIn("if (job?.state === 'canceled') return;",j); self.assertNotIn("if (job?.state === 'canceled') return 'canceled';",j)
 def test_team_storage_history_and_download_button(self):
  r=Path(__file__).resolve().parents[1]
  team_html=(r/'static/team.html').read_text(encoding='utf-8')
  admin_html=(r/'static/admin.html').read_text(encoding='utf-8')
  team_js=(r/'static/team.js').read_text(encoding='utf-8')
  history_js=(r/'static/team-history.js').read_text(encoding='utf-8')
  history_css=(r/'static/team-history.css').read_text(encoding='utf-8')
  self.assertNotIn('id="team-storage-tab"',team_html)
  self.assertIn('id="tab-storage"',admin_html)
  self.assertIn('id="team-history-clear"',team_html)
  self.assertIn("byId('team-history-clear')",team_js)
  self.assertIn('orange-history-download',history_js)
  self.assertIn("icon.dataset.lucide = 'download'",history_js)
  self.assertIn('#team-result-content a.orange-history-download',history_css)
 def test_gallery_person_searchable_dropdown(self):
  r=Path(__file__).resolve().parents[1]
  team_html=(r/'static/team.html').read_text(encoding='utf-8')
  team_css=(r/'static/team.css').read_text(encoding='utf-8')
  team_js=(r/'static/team.js').read_text(encoding='utf-8')
  self.assertIn('id="team-history-person-trigger"',team_html)
  self.assertIn('id="team-history-person-menu"',team_html)
  self.assertGreater(team_html.index('id="team-history-person-search"'),team_html.index('id="team-history-person-menu"'))
  self.assertIn('.team-person-trigger',team_css)
  self.assertIn('.team-person-menu',team_css)
  self.assertNotIn('clearButton.disabled = pending;',team_js)
  self.assertIn('clearButton.disabled = Boolean(pending || !generationHistory.total);',team_js)
 def test_system_access_mode_and_enterprise_ui(self):
  r=Path(__file__).resolve().parents[1]
  admin_html=(r/'static/admin.html').read_text(encoding='utf-8')
  admin_js=(r/'static/admin.js').read_text(encoding='utf-8')
  self.assertIn('id="listener-mode-help"',admin_html)
  self.assertIn('id="listener-lan-http-row"',admin_html)
  self.assertIn('id="team-enterprise-status"',admin_html)
  self.assertIn('Allow remote Admin over LAN HTTP',admin_js)
  self.assertIn('Allow direct LAN HTTP (without HTTPS proxy)',admin_js)
  self.assertIn('function renderEnterpriseStatus()',admin_js)
 def test_oidc_enterprise_status(self):
  with patch.dict(os.environ,{},clear=True):
   empty=oidc.enterprise_status()
   self.assertFalse(empty['oidc_configured'])
   self.assertFalse(empty['oidc_active'])
   self.assertEqual(empty['issues'],[])
  env={'ORANGE_RUNNING_ACCESS_MODE':'team','ORANGE_TEAM_ORIGIN':'https://orange.example.com','ORANGE_TEAM_PROXY_IPS':'127.0.0.1','ORANGE_OIDC_ISSUER':'https://idp.example.com','ORANGE_OIDC_CLIENT_ID':'orange-web','ORANGE_OIDC_CLIENT_SECRET':'super-secret-value','ORANGE_OIDC_TOKEN_AUTH_METHOD':'client_secret_post'}
  req=SimpleNamespace(url=SimpleNamespace(scheme='https',netloc='orange.example.com'))
  with patch.dict(os.environ,env,clear=True):
   configured=oidc.enterprise_status(req)
   self.assertTrue(configured['oidc_configured'])
   self.assertTrue(configured['oidc_active'])
   self.assertTrue(configured['oidc_client_secret_set'])
   self.assertTrue(configured['proxy_ips_configured'])
   self.assertEqual(configured['oidc_redirect_uri'],'https://orange.example.com/api/team/oidc/callback')
   self.assertEqual(configured['issues'],[])
   self.assertNotIn('super-secret-value',str(configured))
  bad_env={'ORANGE_TEAM_ORIGIN':'http://orange.example.com','ORANGE_TEAM_PROXY_IPS':'*','ORANGE_OIDC_ISSUER':'http://idp.example.com','ORANGE_OIDC_TOKEN_AUTH_METHOD':'none'}
  with patch.dict(os.environ,bad_env,clear=True):
   broken=oidc.enterprise_status()
   self.assertFalse(broken['oidc_configured'])
   self.assertEqual(len(broken['issues']),5)
 def test_prompt_enhancement_shared_mode_policy(self):
  r=Path(__file__).resolve().parents[1]
  admin_html=(r/'static/admin.html').read_text(encoding='utf-8')
  admin_js=(r/'static/admin.js').read_text(encoding='utf-8')
  self.assertIn('id="setting-llm-allow-shared"',admin_html)
  self.assertIn('id="llm-local-access-note"',admin_html)
  self.assertIn('function updateLlmSharedAccessUi()',admin_js)
  local_ollama={'enabled':True,'provider':'openai-compatible','baseUrl':'http://127.0.0.1:11434/v1'}
  managed={'enabled':True,'provider':'managed'}
  lan_ollama={'enabled':True,'provider':'openai-compatible','baseUrl':'http://192.168.1.50:11434/v1'}
  cloud={'enabled':True,'provider':'openai-cloud'}
  cloud_shared={**cloud,'allowShared':True}
  remote_compat={'enabled':True,'provider':'openai-compatible','baseUrl':'https://api.example.com/v1'}
  for cfg in (local_ollama,managed,lan_ollama):
   self.assertTrue(access.is_local_llm(cfg))
  for cfg in (cloud,remote_compat):
   self.assertFalse(access.is_local_llm(cfg))
  for mode in ('local','open-lan','team'):
   with patch.dict(os.environ,{'ORANGE_RUNNING_ACCESS_MODE':mode},clear=True):
    self.assertTrue(access.enhancement_allowed(local_ollama))
    self.assertTrue(access.enhancement_allowed(managed))
    self.assertTrue(access.enhancement_allowed(cloud_shared))
    self.assertEqual(access.enhancement_allowed(cloud),mode=='local')
    self.assertEqual(access.enhancement_allowed(remote_compat),mode=='local')
  with patch.dict(os.environ,{'ORANGE_RUNNING_ACCESS_MODE':'open-lan','ORANGE_LAN_PROMPT_ENHANCEMENT':'1'},clear=True):
   self.assertTrue(access.enhancement_allowed(cloud))
