from django.contrib import messages
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.permissions import require_cap

from . import services
from .models import BackupRun


@require_cap("manage_backups")
def index(request):
    try:
        folder, problem = services.backup_dir(), ""
    except services.BackupError as exc:
        folder, problem = None, str(exc)
    return render(
        request,
        "backups/index.html",
        {
            "runs": BackupRun.objects.select_related("triggered_by")[:60],
            "folder": folder,
            "problem": problem,
            "alerts": services.alerts(),
            "disk": services.disk() if folder else None,
            "retention": (
                services.settings.BACKUP_RETENTION_DAILY,
                services.settings.BACKUP_RETENTION_WEEKLY,
                services.settings.BACKUP_RETENTION_MONTHLY,
            ),
        },
    )


@require_POST
@require_cap("manage_backups")
def run_now(request):
    run = services.run_backup(user=request.user)
    if run.state == BackupRun.State.OK:
        messages.success(request, f"Backup finished: {run.total_size / 1024**2:.1f} MB. {run.message}")
    else:
        messages.error(request, f"Backup failed: {run.message}")
    return redirect("backups:index")
