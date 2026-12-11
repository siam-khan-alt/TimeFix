from django.contrib import admin

from apps.followups.models import Complaint, ContactLog, Feedback, FollowUp

admin.site.register([FollowUp, ContactLog, Complaint, Feedback])
