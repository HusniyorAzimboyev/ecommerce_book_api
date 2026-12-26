from django.utils.translation import gettext as _
from rest_framework.decorators import api_view
from rest_framework.response import Response

from api.i18n import request_language

from .services import AiFailed, AiNotConfigured, ai_recommends

@api_view(['GET'])
def dummy(request):
    return Response({"nn":"yes"}, status=200)

@api_view(['POST'])
def survey_recommendations(request):
    survey_response = request.data
    if not survey_response:
        return Response({"error": "survey_response is required"}, status=400)
    try:
        recommendations = ai_recommends(survey_response, request_language(request))["result"]
    except AiNotConfigured:
        return Response({"error": _("AI recommendations are not available right now.")}, status=503)
    except AiFailed:
        return Response({"error": _("The AI could not answer. Please try again.")}, status=502)
    # recommendations = "snasjncikudsn jndsiujcnskijb2 oaibdvodncoiands"
    return Response({"recommendations": recommendations}, status=200)

