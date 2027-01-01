from unittest import mock

import requests
from django.conf import settings
from django.core.cache import caches
from django.test import override_settings
from rest_framework.test import APITestCase

URL = "/api/v1/ai/recommend/"
ANSWERS = {"Which pace do you prefer?": "Balanced"}


def provider_says(body=None, **kwargs):
    reply = mock.Mock(**kwargs)
    reply.json.return_value = body
    return reply


def local_caches(**extra):
    """In-memory limit counters, so the tests never touch a real Redis."""
    memory = {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}
    return {"default": memory, "ai_limits": {**memory, "LOCATION": "ai-limits-test"}, **extra}


def clear_limits():
    for alias in settings.CACHES:
        caches[alias].clear()


@override_settings(RAPIDAPI_KEY="test-key", CACHES=local_caches())
@mock.patch("aiagent.services.requests.post")
class RecommendTests(APITestCase):
    def setUp(self):
        clear_limits()

    def ask(self):
        return self.client.post(URL, ANSWERS, format="json")

    def test_returns_the_recommendations(self, post):
        post.return_value = provider_says({"result": "Read this one."})
        res = self.ask()
        self.assertEqual((res.status_code, res.data), (200, {"recommendations": "Read this one."}))
        self.assertEqual(post.call_args.kwargs["headers"]["x-rapidapi-key"], "test-key")
        self.assertLessEqual(max(post.call_args.kwargs["timeout"]), 30)

    @override_settings(RAPIDAPI_KEY="")
    def test_without_a_key_the_provider_is_not_called(self, post):
        res = self.ask()
        self.assertEqual(res.status_code, 503)
        self.assertIn("error", res.data)
        post.assert_not_called()

    def test_asks_in_the_visitors_language_and_answers_errors_in_it(self, post):
        post.return_value = provider_says({"message": "quota exceeded"})
        res = self.client.post(URL + "?lang=ru", ANSWERS, format="json")
        self.assertEqual(res.data["error"], "ИИ не смог ответить. Попробуйте ещё раз.")
        self.assertIn("in Russian", post.call_args.kwargs["json"]["messages"][0]["content"])
        with override_settings(RAPIDAPI_KEY=""):
            res = self.client.post(URL + "?lang=ru", ANSWERS, format="json")
        self.assertEqual(res.data["error"], "Подборки от ИИ сейчас недоступны.")

    def test_provider_unreachable(self, post):
        post.side_effect = requests.ConnectionError()
        self.assertEqual(self.ask().status_code, 502)

    def test_provider_refuses(self, post):
        reply = provider_says({"message": "You are not subscribed to this API."})
        reply.raise_for_status.side_effect = requests.HTTPError()
        post.return_value = reply
        self.assertEqual(self.ask().status_code, 502)

    def test_provider_answers_with_something_else(self, post):
        for body in ({"message": "quota exceeded"}, {"result": ""}, ["result"]):
            post.return_value = provider_says(body)
            self.assertEqual(self.ask().status_code, 502, body)

    def test_provider_answers_with_no_json(self, post):
        reply = provider_says()
        reply.json.side_effect = ValueError()
        post.return_value = reply
        self.assertEqual(self.ask().status_code, 502)

    def test_a_visitor_is_limited_per_minute(self, post):
        post.return_value = provider_says({"result": "Read this one."})
        self.assertEqual([self.ask().status_code for _ in range(3)], [200, 200, 200])
        res = self.ask()
        self.assertEqual(res.status_code, 429)
        self.assertIn("error", res.data)
        self.assertGreater(int(res["Retry-After"]), 0)
        self.assertEqual(post.call_count, 3)
        # Another visitor has an allowance of their own.
        res = self.client.post(URL, ANSWERS, format="json", REMOTE_ADDR="10.0.0.9")
        self.assertEqual(res.status_code, 200)

    def test_a_visitor_is_limited_per_day_and_refused_tries_do_not_count(self, post):
        post.return_value = provider_says({"result": "Read this one."})
        with mock.patch("rest_framework.throttling.SimpleRateThrottle.timer") as clock:
            codes = []
            for minute in range(8):
                clock.return_value = 1_000_000 + minute * 61
                codes += [self.ask().status_code for _ in range(5)]
        self.assertEqual(codes.count(200), 20)
        self.assertEqual(post.call_count, 20)

    def test_the_limit_message_is_in_the_visitors_language(self, post):
        post.return_value = provider_says({"result": "Read this one."})
        for _ in range(3):
            self.ask()
        seen = {lang: self.client.post(f"{URL}?lang={lang}", ANSWERS, format="json").data["error"]
                for lang in ("en", "uz", "ru")}
        self.assertEqual(seen["en"], "Too many requests for AI picks. Please try again later.")
        self.assertEqual(seen["uz"], "Sun’iy intellekt tavsiyalari uchun so‘rovlar juda ko‘p. Keyinroq urinib ko‘ring.")
        self.assertEqual(seen["ru"], "Слишком много запросов подборки от ИИ. Попробуйте позже.")

    def test_long_or_oddly_shaped_answers_are_not_sent_on(self, post):
        too_much = (
            {"q": "x" * 501},
            {"q" * 301: "x"},
            {f"q{i}": "x" for i in range(13)},
            {f"q{i}": "x" * 500 for i in range(9)},
        )
        for i, body in enumerate(too_much + ({"q": ["x"]}, {"q": {"a": "b"}}, ["x"], "x", {})):
            clear_limits()
            res = self.client.post(URL, body, format="json")
            self.assertEqual(res.status_code, 400, i)
            self.assertIn("error", res.data)
        clear_limits()
        res = self.client.post(URL + "?lang=uz", too_much[0], format="json")
        self.assertEqual(res.data["error"], "Javoblaringiz juda uzun. Qisqartirib, qayta urinib ko‘ring.")
        clear_limits()
        res = self.client.post(URL, {"q": "x" * 40_000}, format="json")
        self.assertEqual(res.status_code, 413)
        post.assert_not_called()

    def test_full_length_answers_are_accepted(self, post):
        post.return_value = provider_says({"result": "Read this one."})
        answers = {f"Вопрос номер {i}? " + "я" * 80: "ю" * (500 if i < 3 else 10) for i in range(8)}
        self.assertEqual(self.client.post(URL, answers, format="json").status_code, 200)

    def test_still_limited_when_redis_is_down(self, post):
        post.return_value = provider_says({"result": "Read this one."})
        unreachable = {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": "redis://127.0.0.1:1/0",
                       "OPTIONS": {"socket_connect_timeout": 0.2, "socket_timeout": 0.2}}
        with override_settings(CACHES={**local_caches(), "ai_limits": unreachable}):
            self.assertEqual([self.ask().status_code for _ in range(4)], [200, 200, 200, 429])
