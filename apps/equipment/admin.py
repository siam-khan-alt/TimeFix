from django.contrib import admin

from apps.equipment.models import Equipment, EquipmentMaintenance

admin.site.register([Equipment, EquipmentMaintenance])
