from django.urls import path

from . import views

app_name = "plugins"

urlpatterns = [
    path("plugins/", views.plugin_admin, name="admin"),
    path("plugins/open-folder/", views.plugin_open_folder, name="open_folder"),
    path("plugins/api/", views.api_reference, name="api"),
    path("plugins/toggle/<str:shape>/<str:name>/", views.plugin_toggle, name="toggle"),
    path("plugins/copy/<str:shape>/<str:name>/", views.plugin_copy, name="copy"),
    path("plugins/examples/<str:filename>/copy/", views.example_copy, name="example_copy"),
    path("plugins/tool/<str:name>/", views.tool_run, name="tool"),
    path("plugins/cache/<str:name>/<str:code>/", views.cache_action_run, name="cache_action"),
    path("plugins/bulk/<str:name>/", views.bulk_action_run, name="bulk_action"),
    path("plugins/export/<str:name>/", views.export_run, name="export"),
    path("plugins/import/<str:name>/", views.importer_run, name="importer"),
    path("plugins/result/<str:shape>/<str:name>/", views.last_result, name="result"),
    path("plugins/cancel/<str:task_id>/", views.task_cancel, name="cancel"),
    path("plugins/file/<str:token>/<str:filename>", views.file_download, name="file"),
    path("plugins/save-filter/", views.save_filter, name="save_filter"),
]
