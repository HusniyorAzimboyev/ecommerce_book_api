from unittest import mock

import requests
from django.test import override_settings
from rest_framework.test import APITestCase

URL = "/api/v1/ai/recommend/"
ANSWERS = {"Which pace do you prefer?": "Balanced"}


def provider_says(body=None, **kwargs):
    reply = mock.Mock(**kwargs)
    reply.json.return_value = body
    return reply


@override_settings(RAPIDAPI_KEY="test-key")
@mock.patch("aiagent.services.requests.post")
class RecommendTests(APITestCase):
    def ask(self):
        return self.client.post(URL, ANSWERS, format="json")

    def test_returns_the_recommendations(self, post):
        post.return_value = provider_says({"result": "Read this one."})
        res = self.ask()
        self.assertEqual((res.status_code, res.data), (200, {"recommendations": "Read this one."}))
        self.assertEqual(post.call_args.kwargs["headers"]["x-rapidapi-key"], "test-key")
        self.assertIn("timeout", post.call_args.kwargs)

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
