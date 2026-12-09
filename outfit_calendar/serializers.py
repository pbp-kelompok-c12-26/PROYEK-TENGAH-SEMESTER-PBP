from rest_framework import serializers

from digital_wardrobe.models import Outfit

from .models import OutfitSchedule, ScheduledItem


class ScheduledItemSerializer(serializers.ModelSerializer):
    """Pakaian di jadwal + data yang ditampilkan kalender & schedule_detail.html."""
    clothing_item_id = serializers.IntegerField(read_only=True)
    is_deleted = serializers.BooleanField(read_only=True)
    image = serializers.SerializerMethodField()
    category_label = serializers.SerializerMethodField()
    size_label = serializers.SerializerMethodField()
    status_label = serializers.SerializerMethodField()
    is_swapped_away = serializers.SerializerMethodField()

    class Meta:
        model = ScheduledItem
        fields = [
            'id', 'clothing_item_id', 'name', 'is_deleted', 'image',
            'category_label', 'size_label', 'status_label', 'is_swapped_away',
        ]

    def _item(self, entry):
        item = entry.clothing_item
        if item is not None:
            item.seen_by(entry.schedule.user_id)  # pakaian yang sudah ditukar -> "tidak tersedia"
        return item

    def get_image(self, entry) -> str:
        item = self._item(entry)
        if item is None or not item.image:
            return ''
        request = self.context.get('request')
        return request.build_absolute_uri(item.image.url) if request else item.image.url

    def get_category_label(self, entry) -> str:
        item = self._item(entry)
        return item.get_category_display() if item else ''

    def get_size_label(self, entry) -> str:
        item = self._item(entry)
        return item.size_label if item else ''

    def get_status_label(self, entry) -> str:
        item = self._item(entry)
        return item.status_label if item else ''

    def get_is_swapped_away(self, entry) -> bool:
        item = self._item(entry)
        return bool(item and item.is_swapped_away)


class OutfitScheduleSerializer(serializers.ModelSerializer):
    outfit_id = serializers.PrimaryKeyRelatedField(source='outfit', queryset=Outfit.objects.all())
    outfit_name = serializers.CharField(read_only=True)
    display_name = serializers.CharField(read_only=True)
    worn_items = ScheduledItemSerializer(many=True, read_only=True)

    class Meta:
        model = OutfitSchedule
        fields = [
            'id', 'date', 'outfit_id', 'outfit_name', 'display_name', 'note',
            'worn_items', 'created_at', 'updated_at',
        ]
        read_only_fields = ['outfit_name', 'display_name', 'worn_items', 'created_at', 'updated_at']

    def validate(self, attrs):
        user = self.context['request'].user
        outfit = attrs.get('outfit', getattr(self.instance, 'outfit', None))
        day = attrs.get('date', getattr(self.instance, 'date', None))
        # Jadwal lampau yang outfit-nya sudah dihapus tetap boleh diedit (tanggal/catatan)
        # selama outfit tidak diganti; outfit_id cukup tidak dikirim.
        keeps_deleted_outfit = outfit is None and self.instance is not None and self.instance.outfit_id is None
        if not keeps_deleted_outfit and (outfit is None or outfit.user_id != user.id):
            raise serializers.ValidationError({'outfit_id': 'Outfit yang dipilih tidak valid.'})
        duplicate = OutfitSchedule.objects.filter(user=user, date=day)
        if self.instance:
            duplicate = duplicate.exclude(pk=self.instance.pk)
        if duplicate.exists():
            raise serializers.ValidationError({'date': 'Tanggal ini sudah punya jadwal outfit. Edit jadwalnya saja.'})
        return attrs

    def create(self, validated_data):
        schedule = OutfitSchedule.objects.create(user=self.context['request'].user, **validated_data)
        schedule.save_snapshot()
        schedule.update_last_worn()
        return schedule

    def update(self, instance, validated_data):
        old_outfit_id = instance.outfit_id
        old_item_ids = list(instance.worn_items.values_list('clothing_item_id', flat=True))
        for field, value in validated_data.items():
            setattr(instance, field, value)
        instance.save()
        instance.refresh_after_edit(old_outfit_id, old_item_ids)
        return instance
