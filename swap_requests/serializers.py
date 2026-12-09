from rest_framework import serializers

from accounts.models import UserProfile
from digital_wardrobe.models import ClothingItem
from digital_wardrobe.serializers import ClothingItemSummarySerializer
from items_for_swap.models import ItemForSwap

from .forms import offerable_items
from .models import SwapRequest


def _absolute_url(request, file_field):
    """URL absolut file media (foto profil) supaya bisa dibuka dari aplikasi mobile."""
    if not file_field:
        return None
    url = file_field.url
    return request.build_absolute_uri(url) if request else url


def party_data(user, request, *, stats=False, contact=False):
    """Data pihak swap yang ditampilkan halaman web (avatar, nama, overview, kontak)."""
    profile = UserProfile.for_user(user)
    data = {
        'username': user.username,
        'name': profile.name,
        'profile_picture': _absolute_url(request, profile.profile_picture),
        'domicile': profile.domicile,
    }
    if stats:
        # Import di sini agar tidak terjadi import melingkar dengan views.py.
        from .views import _party_summary
        summary = _party_summary(user)
        data.update({
            'wardrobe_count': summary['wardrobe_count'],
            'likes_count': summary['likes_count'],
            'completed_swap_count': summary['completed_swap_count'],
        })
    if contact:
        data.update({'phone_number': profile.phone_number or '', 'email': user.email or ''})
    return data


def requested_listing_id(swap):
    """ID listing Items for Swap pada siklus request ini (sama dengan views._detail_context)."""
    if not (swap.requested_item_id and swap.requested_listing_cycle_key):
        return None
    listing_id = swap.requested_listing_cycle_key.partition(':')[0]
    if not listing_id.isdigit():
        return None
    candidate = ItemForSwap.objects.filter(
        pk=int(listing_id), clothing_item_id=swap.requested_item_id, user=swap.owner,
    ).first()
    if candidate and candidate.cycle_key == swap.requested_listing_cycle_key:
        return candidate.pk
    return None


class SwapItemSerializer(ClothingItemSummarySerializer):
    """Ringkasan pakaian + label pilihan untuk kartu overview dan form swap."""

    category_label = serializers.CharField(source='get_category_display', read_only=True)
    condition_label = serializers.CharField(source='get_condition_display', read_only=True)
    color_label = serializers.CharField(source='get_color_display', read_only=True)
    gender_label = serializers.CharField(source='get_gender_display', read_only=True)
    owner = serializers.CharField(source='user.username', read_only=True)

    class Meta(ClothingItemSummarySerializer.Meta):
        fields = ClothingItemSummarySerializer.Meta.fields + [
            'gender', 'category_label', 'condition_label', 'color_label',
            'gender_label', 'owner',
        ]


class SwapRequestSerializer(serializers.ModelSerializer):
    requester = serializers.CharField(source='requester.username', read_only=True)
    owner = serializers.CharField(source='owner.username', read_only=True)
    requested_item = SwapItemSerializer(read_only=True)
    offered_item = SwapItemSerializer(read_only=True)
    code = serializers.CharField(read_only=True)
    status_note = serializers.CharField(read_only=True)
    status_label = serializers.CharField(source='get_status_display', read_only=True)
    role = serializers.SerializerMethodField()
    requester_profile = serializers.SerializerMethodField()
    owner_profile = serializers.SerializerMethodField()
    unread_count = serializers.SerializerMethodField()
    can_edit = serializers.SerializerMethodField()
    can_respond = serializers.SerializerMethodField()
    can_delete = serializers.BooleanField(read_only=True)
    requested_listing_id = serializers.SerializerMethodField()

    class Meta:
        model = SwapRequest
        fields = [
            'id', 'code', 'requester', 'owner', 'requested_item', 'offered_item',
            'requested_item_name', 'offered_item_name', 'message', 'status',
            'status_note', 'requester_confirmation', 'owner_confirmation', 'role',
            'created_at', 'updated_at', 'responded_at', 'completed_at',
            # Field tambahan (read-only) untuk aplikasi mobile.
            'status_label', 'requester_profile', 'owner_profile', 'unread_count',
            'can_edit', 'can_respond', 'can_delete', 'requested_listing_cycle_key',
            'requested_listing_returned_to_wardrobe', 'requested_listing_id',
        ]
        read_only_fields = fields

    def _user(self):
        request = self.context.get('request')
        return request.user if request else None

    def _is_detail(self):
        return bool(self.context.get('detail'))

    def get_role(self, obj) -> str | None:
        request = self.context.get('request')
        return obj.role_of(request.user) if request else None

    def _party(self, obj, user):
        # Statistik & kontak hanya dikirim di detail, sama seperti halaman detail web.
        # Kontak hanya terbuka saat Awaiting exchange (callout "Kontak untuk pertukaran").
        detail = self._is_detail()
        return party_data(
            user, self.context.get('request'),
            stats=detail, contact=detail and obj.status == SwapRequest.AWAITING,
        )

    def get_requester_profile(self, obj) -> dict | None:
        return self._party(obj, obj.requester)

    def get_owner_profile(self, obj) -> dict | None:
        return self._party(obj, obj.owner)

    def get_unread_count(self, obj) -> int:
        annotated = getattr(obj, 'unread_notification_count', None)
        if annotated is not None:
            return annotated
        user = self._user()
        if user is None:
            return 0
        return obj.notifications.filter(recipient=user, read_at__isnull=True).count()

    def get_can_edit(self, obj) -> bool:
        user = self._user()
        return bool(user and obj.can_edit(user))

    def get_can_respond(self, obj) -> bool:
        user = self._user()
        return bool(user and obj.can_respond(user))

    def get_requested_listing_id(self, obj) -> int | None:
        return requested_listing_id(obj) if self._is_detail() else None


class SwapRequestCreateSerializer(serializers.ModelSerializer):
    requested_item_id = serializers.PrimaryKeyRelatedField(
        source='requested_item', queryset=ClothingItem.objects.all(), write_only=True,
    )
    offered_item_id = serializers.PrimaryKeyRelatedField(
        source='offered_item', queryset=ClothingItem.objects.all(), write_only=True,
    )

    class Meta:
        model = SwapRequest
        fields = ['requested_item_id', 'offered_item_id', 'message']

    def validate(self, attrs):
        user = self.context['request'].user
        requested = attrs['requested_item']
        offered = attrs['offered_item']
        listing = ItemForSwap.objects.available().filter(
            clothing_item=requested, clothing_item__deleted_at__isnull=True,
            clothing_item__is_listed_for_swap=True,
        ).first()
        if listing is None:
            raise serializers.ValidationError({'requested_item_id': 'Pakaian yang diminta sudah tidak tersedia untuk ditukar.'})
        if requested.user_id == user.id:
            raise serializers.ValidationError({'requested_item_id': 'Kamu tidak bisa mengajukan swap untuk pakaianmu sendiri.'})
        if offered not in offerable_items(user):
            raise serializers.ValidationError({'offered_item_id': 'Pakaian yang ditawarkan tidak valid atau sedang dipakai request aktif.'})
        # Sama dengan views.create & form-context: satu request aktif per pakaian yang diminta.
        if SwapRequest.objects.filter(
            requester=user, requested_item=requested,
            status__in=(SwapRequest.PENDING, SwapRequest.AWAITING), requester_hidden=False,
        ).exists():
            raise serializers.ValidationError(
                'Kamu sudah memiliki request aktif untuk pakaian ini. Lanjutkan dari detail request tersebut.'
            )
        if SwapRequest.objects.filter(
            requester=user, requested_item=requested, offered_item=offered,
            status=SwapRequest.PENDING,
        ).exists():
            raise serializers.ValidationError('Kamu sudah mengirim request yang sama dan masih menunggu jawaban.')
        attrs['listing'] = listing
        return attrs

    def create(self, validated_data):
        listing = validated_data.pop('listing')
        requested = validated_data['requested_item']
        offered = validated_data['offered_item']
        return SwapRequest.objects.create(
            requester=self.context['request'].user,
            owner=requested.user,
            requested_item=requested,
            offered_item=offered,
            requested_item_name=requested.name,
            offered_item_name=offered.name,
            requested_listing_cycle_key=listing.cycle_key,
            **{key: value for key, value in validated_data.items()
               if key not in ('requested_item', 'offered_item')},
        )


class SwapRequestUpdateSerializer(serializers.ModelSerializer):
    offered_item_id = serializers.PrimaryKeyRelatedField(
        source='offered_item', queryset=ClothingItem.objects.all(), required=False,
    )

    class Meta:
        model = SwapRequest
        fields = ['offered_item_id', 'message']

    def validate_offered_item_id(self, item):
        user = self.context['request'].user
        if item.pk != self.instance.offered_item_id and item not in offerable_items(user):
            raise serializers.ValidationError('Pakaian yang ditawarkan tidak valid atau sedang dipakai request aktif.')
        return item

    def validate(self, attrs):
        offered = attrs.get('offered_item', self.instance.offered_item)
        if not ItemForSwap.objects.available().filter(
            clothing_item=self.instance.requested_item,
            clothing_item__deleted_at__isnull=True,
            clothing_item__is_listed_for_swap=True,
        ).exists():
            raise serializers.ValidationError('Pakaian yang diminta sudah tidak tersedia untuk ditukar.')
        duplicate = SwapRequest.objects.filter(
            requester=self.context['request'].user,
            requested_item=self.instance.requested_item,
            offered_item=offered,
            status=SwapRequest.PENDING,
        ).exclude(pk=self.instance.pk)
        if duplicate.exists():
            raise serializers.ValidationError('Kamu sudah mengirim request yang sama dan masih menunggu jawaban.')
        return attrs

    def update(self, instance, validated_data):
        offered = validated_data.get('offered_item')
        if offered:
            instance.offered_item_name = offered.name
        return super().update(instance, validated_data)
