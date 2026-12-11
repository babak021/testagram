from django.conf import settings
from django.contrib import admin
from django.contrib.auth import views as auth
from django.urls import path
from core import views as v
from core.security import ThrottledLogin
from core.setup import setup
from channels_ import views as hooks
from insights import views as ins
from inbox import views as ibx
from crm import views as crm

urlpatterns = [
    path("setup/", setup, name="setup"),
    path("login/", ThrottledLogin.as_view(template_name="login.html"), name="login"),
    path("logout/", auth.LogoutView.as_view(), name="logout"),
    path("", v.dashboard, name="dashboard"),
    path("rules/", v.rules, name="rules"),
    path("rules/posts/", v.rule_posts, name="rule_posts"),
    path("rules/posts/<int:account_id>/data/", v.rule_posts_data, name="rule_posts_data"),
    path("rules/<int:pk>/switch/", v.rule_switch, name="rule_switch"),
    path("rules/new/", v.rule_edit, name="rule_new"),
    path("rules/<int:pk>/", v.rule_edit, name="rule_edit"),
    path("rules/<int:pk>/delete/", v.rule_delete, name="rule_delete"),
    path("rules/<int:pk>/test/", v.rule_test, name="rule_test"),
    path("rules/follow-test/<int:account_id>/", v.follow_test, name="follow_test"),
    path("rules/content/<int:account_id>/", v.content_list, name="content_list"),
    path("queue/", v.queue, name="queue"),
    path("queue/<int:pk>/<str:op>/", v.queue_op, name="queue_op"),
    path("pause/", v.pause, name="pause"),
    path("posts/", v.posts, name="posts"),
    path("posts/new/", v.post_new, name="post_new"),
    path("studio/", v.studio, name="studio"),
    path("studio/images/", v.studio_images, name="studio_images"),
    path("studio/videos/", v.studio_videos, name="studio_videos"),
    path("posts/<int:pk>/edit/", v.post_edit, name="post_edit"),
    path("posts/<int:pk>/delete/", v.post_delete, name="post_delete"),
    path("accounts/", v.accounts, name="accounts"),
    path("accounts/connect/<str:platform>/", v.connect, name="connect"),
    path("accounts/callback/<str:token>/", v.connect_callback, name="connect_callback"),
    path("accounts/status/", v.connect_status, name="connect_status"),
    path("accounts/conn/", v.conn_status, name="conn_status"),
    path("accounts/wa/status/", v.wa_status, name="wa_status"),
    path("accounts/<int:pk>/remove/", v.account_remove, name="account_remove"),
    path("notices/read/", v.notices_read, name="notices_read"),
    path("telegram/", v.telegram_page, name="telegram"),
    path("whatsapp/", v.whatsapp_page, name="whatsapp"),
    path("whatsapp/chat/", ibx.page, {"wa_page": True}, name="wa_chat_home"),
    path("whatsapp/chat/list/", ibx.rows_part, {"wa_page": True}, name="wa_chat_list"),
    path("whatsapp/chat/<int:pk>/", ibx.page, {"wa_page": True}, name="wa_chat"),
    path("whatsapp/chat/<int:pk>/messages/", ibx.messages_part, {"wa_page": True}, name="wa_chat_msgs"),
    path("whatsapp/reconnect/", v.wa_reconnect, name="wa_reconnect"),
    path("inbox/", ibx.page, name="inbox"),
    path("inbox/<str:p>/<str:g>/", ibx.page, name="inbox_tab"),
    path("inbox/<str:p>/<str:g>/list/", ibx.rows_part, name="inbox_list"),
    path("inbox/<str:p>/<str:g>/<int:pk>/", ibx.page, name="inbox_chat"),
    path("inbox/<str:p>/<str:g>/<int:pk>/messages/", ibx.messages_part, name="inbox_msgs"),
    path("customers/", crm.customers, name="crm"),
    path("customers/stats/", crm.stats, name="crm_stats"),
    path("customers/<int:pk>/", crm.customer, name="crm_one"),
    path("analytics/", ins.analytics_page, name="analytics"),
    path("analytics/post/<int:pk>/", ins.analytics_post, name="analytics_post"),
    path("analytics/refresh/", ins.analytics_refresh, name="analytics_refresh"),
    path("analytics/ai/", ins.ai_start, name="analytics_ai"),
    path("analytics/ai/<int:pk>/", ins.ai_status, name="analytics_ai_status"),
    path("settings/", v.settings_page, name="settings"),
    path("settings/update/state/", v.update_state, name="update_state"),
    path("behavior/", v.behavior, name="behavior"),
    path("hooks/zernio/", hooks.zernio_hook),
    path("hooks/wa/", hooks.wa_hook),
    path("hooks/tg/<int:account_id>/", hooks.tg_hook),
    path(f"{settings.ADMIN_PATH}/", admin.site.urls),
]
