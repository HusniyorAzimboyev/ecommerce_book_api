from django import template

from api.admin_overview import overview

register = template.Library()


@register.inclusion_tag("api/admin/overview.html", takes_context=True)
def admin_overview(context):
    return {"sections": overview(context["request"])}
