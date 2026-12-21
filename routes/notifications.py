from flask import Blueprint, jsonify, session, url_for
from helper import has_permission, login_required

from repositories.notifications_repository import NotificationsRepository
from services.notifications_service import NotificationsService
from routes.dashboard import service as dashboard_service

notification_bp = Blueprint(
    "notifications",
    __name__
)

repository = NotificationsRepository()
service = NotificationsService(repository)

@notification_bp.route("/notifications")
@login_required
def get_notifications():

    notifications = (
        service.get_notification_summary(
            session["user_id"]
        )
    )

    if has_permission("test_catalog.view"):
        due_count = sum(
            row["action"] == "Remove from oven"
            for row in dashboard_service.get_after_storage_schedule()
        )
        if due_count:
            notifications.insert(0, {
                "type": "afterstorage_removal",
                "title": "Afterstorage: uit de oven halen",
                "message": f"{due_count} batch(es) kunnen uit de oven worden gehaald.",
                "link": url_for("tests.afterstorage"),
                "count": due_count,
                "unread_count": due_count,
                "dismissible": False,
            })

    for notification in notifications:
        if notification["dismissible"]:
            notification["dismiss_url"] = url_for(
                "notifications.dismiss_limit_batch_notification",
                notification_id=notification["notification_id"]
            )

    has_unread = any(
        notification["unread_count"] > 0
        for notification in notifications
    )

    return jsonify({
        "has_unread": has_unread,
        "notifications": notifications
    })

@notification_bp.route("/notifications/mark-read",methods=["POST"])
@login_required
def mark_notifications_read():
    service.mark_notifications_read(
        session["user_id"]
    )

    return jsonify({
        "success": True
    })


@notification_bp.route(
    "/notifications/<int:notification_id>/dismiss",
    methods=["POST"]
)
@login_required
def dismiss_limit_batch_notification(notification_id):
    dismissed = service.dismiss_limit_batch_notification(
        user_id=session["user_id"],
        notification_id=notification_id
    )
    if not dismissed:
        return jsonify({"success": False}), 404

    return jsonify({"success": True})