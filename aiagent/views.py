from django.utils import translation
from django.utils.translation import gettext_lazy as _
from rest_framework import permissions
from rest_framework.decorators import api_view
from rest_framework.exceptions import Throttled
from rest_framework.response import Response
from rest_framework.views import APIView

from api.i18n import request_language
from api.throttles import AiDayThrottle, AiMinuteThrottle

from .services import AiFailed, AiNotConfigured, ai_recommends

# The quiz sends 8 short answers keyed by their questions; these leave room above that.
MAX_BODY_BYTES = 32 * 1024
MAX_ANSWERS = 12
MAX_QUESTION_CHARS = 300
MAX_ANSWER_CHARS = 500
MAX_TOTAL_CHARS = 4000

TOO_LONG = _("Your answers are too long. Please shorten them and try again.")
TOO_MANY = _("Too many requests for AI picks. Please try again later.")
NOT_AVAILABLE = _("AI recommendations are not available right now.")
NO_ANSWER = _("The AI could not answer. Please try again.")


def in_visitors_language(request, message):
    # ApiMessagesMiddleware only switches to Russian; these messages exist in Uzbek too.
    with translation.override(request_language(request)):
        return str(message)


def refuse(request, message, status):
    return Response({"error": in_visitors_language(request, message)}, status=status)

@api_view(['GET'])
def dummy(request):
    return Response({"nn":"yes"}, status=200)

class SurveyRecommendations(APIView):
    """Book picks for the quiz answers. Open to signed-out visitors, so strictly limited."""

    permission_classes = [permissions.AllowAny]
    throttle_classes = [AiMinuteThrottle, AiDayThrottle]

    def check_throttles(self, request):
        # Stop at the first limit hit, so a try refused this minute doesn't use up the day.
        for throttle in self.get_throttles():
            if not throttle.allow_request(request, self):
                self.throttled(request, throttle.wait())

    def throttled(self, request, wait):
        error = Throttled()
        error.detail = {"error": in_visitors_language(request, TOO_MANY)}
        error.wait = wait  # sent as Retry-After
        raise error

    def post(self, request):
        if int(request.META.get("CONTENT_LENGTH") or 0) > MAX_BODY_BYTES:
            return refuse(request, TOO_LONG, 413)
        survey = request.data
        if not survey or not isinstance(survey, dict):
            return Response({"error": "survey_response is required"}, status=400)
        answers = dict(survey.items())
        if not all(isinstance(answer, str) for answer in answers.values()):
            return Response({"error": "survey_response is required"}, status=400)
        if (
            len(answers) > MAX_ANSWERS
            or any(len(q) > MAX_QUESTION_CHARS or len(a) > MAX_ANSWER_CHARS for q, a in answers.items())
            or sum(len(q) + len(a) for q, a in answers.items()) > MAX_TOTAL_CHARS
        ):
            return refuse(request, TOO_LONG, 400)
        try:
            recommendations = ai_recommends(answers, request_language(request))["result"]
        except AiNotConfigured:
            return refuse(request, NOT_AVAILABLE, 503)
        except AiFailed:
            return refuse(request, NO_ANSWER, 502)
        return Response({"recommendations": recommendations}, status=200)


survey_recommendations = SurveyRecommendations.as_view()
