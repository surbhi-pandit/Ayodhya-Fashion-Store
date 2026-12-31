import json
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests
from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from . import support_chat_rag


def _mock_response(payload, status_code=200):
    resp = MagicMock()
    resp.status_code = status_code
    resp.ok = 200 <= status_code < 300
    resp.json.return_value = payload
    return resp


@override_settings(
    CHATBOT_MODE='embedded',
    GEMINI_API_KEY='test-gemini-key',
    ENABLE_RATE_LIMITING=False,
)
class EmbeddedSupportChatTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('seed_store')
        cls.user1 = User.objects.create_user(username='chatu1', email='u1@example.com', password='Password!123')
        cls.user2 = User.objects.create_user(username='chatu2', email='u2@example.com', password='Password!123')

    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self._history_db = Path(self._tmpdir.name) / 'test_chat_history.db'
        self._settings_override = override_settings(CHATBOT_HISTORY_DB_PATH=str(self._history_db))
        self._settings_override.enable()

    def tearDown(self):
        self._settings_override.disable()
        self._tmpdir.cleanup()

    def test_widget_renders_on_customer_pages_with_welcome_and_quick_questions(self):
        for url in (reverse('store:home'), reverse('store:catalog'), reverse('store:cart_detail'), reverse('store:login')):
            res = self.client.get(url)
            self.assertEqual(res.status_code, 200)
            self.assertContains(res, 'id="support-chat-toggle"')
            self.assertContains(res, 'id="support-chat-window"')
            self.assertContains(res, 'Hello! Welcome to Ayodhya Fashion Store. How can I help you today?')
            self.assertContains(res, 'What is your return policy?')
            self.assertContains(res, 'How can I track my order?')
            self.assertContains(res, 'What are the shipping charges?')
            self.assertContains(res, 'How can I request an exchange?')
            self.assertContains(res, 'What payment methods are available?')
            self.assertNotContains(res, 'test-gemini-key')
            self.assertNotContains(res, 'GEMINI_API_KEY')

    def test_validation_rejects_empty_invalid_and_oversized_messages(self):
        res = self.client.post(reverse('store:support_chat_send'), data='not-json', content_type='application/json')
        self.assertEqual(res.status_code, 400)

        res = self.client.post(
            reverse('store:support_chat_send'),
            data=json.dumps({'question': '   '}),
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 400)

        res = self.client.post(
            reverse('store:support_chat_send'),
            data=json.dumps({'question': 'a' * 2001}),
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 400)

    @patch('store.support_chat_rag.ask_rag', return_value='Returns are accepted within 7 days of delivery.')
    def test_embedded_send_history_isolation_and_clear_with_real_sqlite(self, mock_ask):
        c1 = Client()
        c2 = Client()
        c1.force_login(self.user1)
        c2.force_login(self.user2)

        # User 1 sends first message (spoofed session_id must be ignored)
        r1 = c1.post(
            reverse('store:support_chat_send'),
            data=json.dumps({'question': 'What is your return policy?', 'session_id': 'spoofed-id-123'}),
            content_type='application/json',
        )
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r1.json()['answer'], 'Returns are accepted within 7 days of delivery.')

        sid1 = c1.session['support_chat_session_id']
        self.assertNotEqual(sid1, 'spoofed-id-123')
        self.assertTrue(sid1.startswith(f'u{self.user1.id}_'))

        # User 1 follow-up receives previous turn in chat_history
        c1.post(
            reverse('store:support_chat_send'),
            data=json.dumps({'question': 'How many days?'}),
            content_type='application/json',
        )
        passed_history = mock_ask.call_args.kwargs['chat_history']
        self.assertEqual(len(passed_history), 2)
        self.assertEqual(passed_history[0]['role'], 'user')
        self.assertEqual(passed_history[1]['role'], 'assistant')

        # User 2 sees an empty isolated history
        r2_hist = c2.get(reverse('store:support_chat_history'))
        self.assertEqual(r2_hist.status_code, 200)
        self.assertEqual(r2_hist.json()['messages'], [])

        # User 1 sees all 4 saved messages
        r1_hist = c1.get(reverse('store:support_chat_history'))
        self.assertEqual(len(r1_hist.json()['messages']), 4)

        # Clearing rotates user1 session and empties history
        d_res = c1.delete(reverse('store:support_chat_history'))
        self.assertEqual(d_res.status_code, 200)
        self.assertNotEqual(c1.session['support_chat_session_id'], sid1)
        self.assertEqual(support_chat_rag.get_recent_history(sid1), [])

    @patch('store.support_chat_rag.ask_rag', side_effect=support_chat_rag.ChatbotUnavailableError('missing key'))
    def test_embedded_unavailable_returns_friendly_503(self, _mock_ask):
        res = self.client.post(
            reverse('store:support_chat_send'),
            data=json.dumps({'question': 'Hello?'}),
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 503)
        self.assertFalse(res.json()['ok'])
        self.assertIn('unavailable', res.json()['error'].lower())

    def test_embedded_health_reports_unconfigured_without_api_key(self):
        with override_settings(GEMINI_API_KEY='', CHATBOT_VECTOR_DB_DIR=str(self._tmpdir.name)):
            with patch.dict('os.environ', {'GEMINI_API_KEY': ''}, clear=False):
                res = self.client.get(reverse('store:support_chat_health'))
                self.assertEqual(res.status_code, 503)
                self.assertEqual(res.json()['mode'], 'embedded')
                self.assertFalse(res.json()['api_key_configured'])


@override_settings(
    CHATBOT_MODE='remote',
    CHATBOT_API_URL='http://chatbot.internal:8001',
    CHATBOT_INTERNAL_API_KEY='test-secret-key',
    ENABLE_RATE_LIMITING=False,
)
class RemoteProxySupportChatTests(TestCase):
    @patch('store.support_chat_views.requests.post')
    def test_remote_proxy_forwards_server_session_and_key(self, mock_post):
        mock_post.return_value = _mock_response({
            'answer': 'Remote answer',
            'status': 'success',
            'session_id': 'ignored',
        })
        res = self.client.post(
            reverse('store:support_chat_send'),
            data=json.dumps({'question': 'Track order', 'session_id': 'spoofed'}),
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 200)
        self.assertNotEqual(mock_post.call_args.kwargs['json']['session_id'], 'spoofed')
        self.assertEqual(mock_post.call_args.kwargs['headers']['X-Internal-API-Key'], 'test-secret-key')

    @patch('store.support_chat_views.requests.post', side_effect=requests.ConnectionError('down'))
    def test_remote_connection_error_returns_503(self, _mock_post):
        res = self.client.post(
            reverse('store:support_chat_send'),
            data=json.dumps({'question': 'Hello?'}),
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 503)

    @patch('store.support_chat_views.requests.post', side_effect=requests.Timeout('slow'))
    def test_remote_timeout_returns_504(self, _mock_post):
        res = self.client.post(
            reverse('store:support_chat_send'),
            data=json.dumps({'question': 'Hello?'}),
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 504)


@override_settings(
    CHATBOT_MODE='embedded',
    GEMINI_API_KEY='test-gemini-key',
    ENABLE_RATE_LIMITING=False,
)
class LLMAIFinderTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('seed_store')

    def test_resolves_moved_chatbot_folder_paths(self):
        vdb = support_chat_rag._resolve_vector_db_dir()
        self.assertIn('AI-Customer-Support-Chatbot', str(vdb))

    @patch('store.support_chat_rag._ensure_rag_initialized')
    def test_llm_rag_finder_filters_hallucinated_skus_and_enforces_budget(self, mock_init):
        from .models import Product

        cheap_product = Product.objects.filter(is_active=True, stock__gt=0).order_by('price').first()
        expensive_product = Product.objects.filter(is_active=True, stock__gt=0).order_by('-price').first()
        budget = int(cheap_product.price) + 100

        fake_doc = MagicMock()
        fake_doc.metadata = {'source': 'Ayodhya_Fashion_Store_Product_Catalog.pdf', 'page': 5}
        fake_doc.page_content = f'{cheap_product.name} ({cheap_product.sku})'

        fake_vstore = MagicMock()
        fake_vstore.similarity_search.return_value = [fake_doc]

        fake_resp = MagicMock()
        fake_resp.output_text = json.dumps({
            'summary': 'Here is a great budget pick from our catalog.',
            'max_budget': budget,
            'recommendations': [
                {'sku': cheap_product.sku, 'match_pct': 94, 'reason': 'Fits budget and use case'},
                {'sku': 'FAKE-HALLUCINATED-999', 'match_pct': 99, 'reason': 'Should be discarded'},
                {'sku': expensive_product.sku, 'match_pct': 91, 'reason': 'Over budget so excluded'},
            ],
        })

        fake_client = MagicMock()
        fake_client.interactions.create.return_value = fake_resp
        mock_init.return_value = (fake_client, fake_vstore, MagicMock())

        # Full page render
        res = self.client.get(reverse('store:ai_finder'), {'prompt': f'best gift under {budget}'})
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'Gemini LLM + Catalog RAG')
        self.assertContains(res, 'Here is a great budget pick from our catalog.')
        self.assertContains(res, cheap_product.name)
        self.assertNotContains(res, 'FAKE-HALLUCINATED-999')

        # AJAX floating popup response
        ajax = self.client.get(
            reverse('store:ai_finder'),
            {'prompt': f'best gift under {budget}'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(ajax.status_code, 200)
        data = ajax.json()
        self.assertEqual(data['engine'], 'llm_rag')
        self.assertEqual(data['ai_summary'], 'Here is a great budget pick from our catalog.')
        self.assertEqual(len(data['results']), 1)
        self.assertEqual(data['results'][0]['id'], cheap_product.id)

    @patch('store.support_chat_rag.recommend_products_with_llm_rag', side_effect=support_chat_rag.ChatbotUnavailableError('no key'))
    def test_ai_finder_gracefully_falls_back_to_local_recommender(self, _mock_llm):
        res = self.client.get(reverse('store:ai_finder'), {'prompt': 'iphone phone'})
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'Local Smart Match')
        ajax = self.client.get(
            reverse('store:ai_finder'),
            {'prompt': 'iphone phone'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(ajax.status_code, 200)
        self.assertEqual(ajax.json()['engine'], 'local_fallback')

    @patch('store.support_chat_rag._ensure_rag_initialized')
    def test_rag_cache_reuses_standalone_answer_but_preserves_followups(self, mock_init):
        support_chat_rag.clear_rag_caches()
        fake_doc = MagicMock()
        fake_doc.metadata = {'source': '04_Return_Policy.pdf', 'page': 1}
        fake_doc.page_content = 'Returns are accepted within 7 days.'
        fake_retriever = MagicMock()
        fake_retriever.invoke.return_value = [fake_doc]
        fake_resp = MagicMock()
        fake_resp.output_text = 'Returns are accepted within 7 days of delivery.'
        fake_client = MagicMock()
        fake_client.interactions.create.return_value = fake_resp
        mock_init.return_value = (fake_client, MagicMock(), fake_retriever)

        a1 = support_chat_rag.ask_rag('What is your return policy?', chat_history=[])
        a2 = support_chat_rag.ask_rag('  what is   your return policy? ', chat_history=[])
        self.assertEqual(a1, a2)
        self.assertEqual(fake_client.interactions.create.call_count, 1)

        # Follow-up with history must bypass cache and use conversation context
        support_chat_rag.ask_rag(
            'What about damaged items?',
            chat_history=[{'role': 'user', 'content': 'return policy'}, {'role': 'assistant', 'content': a1}],
        )
        self.assertGreater(fake_client.interactions.create.call_count, 1)
        support_chat_rag.clear_rag_caches()

    @patch('store.jina_embeddings.requests.post')
    def test_jina_embeddings_client_uses_rag_task_hints_and_sorts_indices(self, mock_post):
        from .jina_embeddings import JinaEmbeddings

        emb = JinaEmbeddings(api_key='jina-test-key', model='jina-embeddings-v5.1-omni-nano', dimensions=768)

        # embed_documents must use retrieval.passage and sort out-of-order responses by index
        mock_post.return_value = _mock_response({
            'data': [
                {'index': 1, 'embedding': [0.2, 0.3]},
                {'index': 0, 'embedding': [0.1, 0.9]},
            ]
        })
        doc_vecs = emb.embed_documents(['doc zero', 'doc one'])
        self.assertEqual(doc_vecs, [[0.1, 0.9], [0.2, 0.3]])
        sent_doc = mock_post.call_args.kwargs['json']
        self.assertEqual(sent_doc['model'], 'jina-embeddings-v5.1-omni-nano')
        self.assertEqual(sent_doc['task'], 'retrieval.passage')
        self.assertEqual(sent_doc['dimensions'], 768)
        self.assertEqual(mock_post.call_args.kwargs['headers']['Authorization'], 'Bearer jina-test-key')

        # embed_query must use retrieval.query
        mock_post.return_value = _mock_response({'data': [{'index': 0, 'embedding': [0.5, 0.5]}]})
        q_vec = emb.embed_query('return policy')
        self.assertEqual(q_vec, [0.5, 0.5])
        self.assertEqual(mock_post.call_args.kwargs['json']['task'], 'retrieval.query')

