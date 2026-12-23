from django import template

from plugin_runtime import registry, state

register = template.Library()


@register.simple_tag
def plugin_entries(shape):
    """Enabled plugins of one shape, for menus (Plugins, Import, Export GPX, bulk toolbar)."""
    return [e for e in registry.list_by_shape(shape) if state.is_enabled(e)]


@register.simple_tag
def plugin_cache_actions(cache):
    """Enabled ``@cache_action`` plugins that apply to a ``Geocache``."""
    data = {"cache_type": getattr(cache, "cache_type", "")}
    return [e for e in registry.list_for_cache(data) if state.is_enabled(e)]
