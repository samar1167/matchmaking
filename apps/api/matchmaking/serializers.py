from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.files.base import ContentFile
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from io import BytesIO
from pathlib import PurePosixPath
from PIL import Image, ImageOps
from .astrology_service import AstrologyService, lustr_parameter_scores
from .models import (
    UserProfile, UserMatchPreference, UserMatch, UserConnection, PrivatePerson, CompatibilityScore, CompatibilityParameter,
    CompatibilityTransaction,
    PaymentRecord, UserPlan, AuthActionToken, ChatConversation, ChatMessage, SearieConversation, SearieMessage,
)

User = get_user_model()

MAX_PROFILE_PICTURE_BYTES = 4 * 1024 * 1024
ALLOWED_PROFILE_PICTURE_TYPES = {'image/jpeg', 'image/png', 'image/webp'}
MIN_PROFILE_PICTURE_DIMENSION = 200
MAX_PROFILE_PICTURE_DIMENSION = 4000
MIN_PROFILE_PICTURE_ASPECT_RATIO = 0.5
MAX_PROFILE_PICTURE_ASPECT_RATIO = 2.0
PROFILE_PICTURE_VARIANT_SPECS = {
    'thumb': (128, 128),
    'card': (320, 320),
    'profile': (640, 640),
}

class RegisterSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, min_length=8)
    email = serializers.EmailField()

    class Meta:
        model = User
        fields = ('id', 'email', 'password')

    def validate_email(self, value):
        email = value.strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise serializers.ValidationError("A user with that email already exists.")
        return email

    def create(self, validated_data):
        email = validated_data['email']
        return User.objects.create_user(
            username=email,
            email=email,
            password=validated_data['password'],
            is_active=False,
        )

class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ('id', 'email', 'first_name', 'last_name')


class EmailTokenObtainPairSerializer(TokenObtainPairSerializer):
    username_field = 'email'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['email'] = serializers.EmailField()
        self.fields['password'] = serializers.CharField(write_only=True)
        self.fields.pop('username', None)

    def validate(self, attrs):
        email = attrs.get('email', '').strip().lower()
        password = attrs.get('password')
        request = self.context.get('request')

        self.user = authenticate(request=request, username=email, password=password)
        if not self.user:
            user = User.objects.filter(email__iexact=email).first()
            if user and not user.is_active:
                raise AuthenticationFailed('Email verification is required before login.')
            raise AuthenticationFailed('No active account found with the given credentials.')

        self.user.last_login = timezone.now()
        self.user.save(update_fields=['last_login'])

        refresh = self.get_token(self.user)
        return {
            'refresh': str(refresh),
            'access': str(refresh.access_token),
        }


class VerifyEmailSerializer(serializers.Serializer):
    token = serializers.CharField()

    def validate(self, attrs):
        token = attrs['token'].strip()
        record = AuthActionToken.objects.filter(
            token=token,
            purpose=AuthActionToken.PURPOSE_EMAIL_VERIFICATION,
        ).select_related('user').first()
        if not record or not record.is_usable:
            raise serializers.ValidationError({'token': 'Invalid or expired verification token.'})
        attrs['record'] = record
        return attrs


class EmailAddressSerializer(serializers.Serializer):
    email = serializers.EmailField()

    def validate_email(self, value):
        return value.strip().lower()


class ResetPasswordSerializer(serializers.Serializer):
    token = serializers.CharField()
    new_password = serializers.CharField(write_only=True, min_length=8)

    def validate(self, attrs):
        token = attrs['token'].strip()
        record = AuthActionToken.objects.filter(
            token=token,
            purpose=AuthActionToken.PURPOSE_PASSWORD_RESET,
        ).select_related('user').first()
        if not record or not record.is_usable:
            raise serializers.ValidationError({'token': 'Invalid or expired reset token.'})

        try:
            validate_password(attrs['new_password'], record.user)
        except Exception as exc:
            raise serializers.ValidationError({'new_password': list(exc)}) from exc

        attrs['record'] = record
        return attrs


class AbsoluteImageUrlField(serializers.ImageField):
    def to_representation(self, value):
        url = super().to_representation(value)
        if not url:
            return url

        request = self.context.get('request')
        if request and url.startswith('/'):
            return request.build_absolute_uri(url)

        return url


def build_storage_url(storage, name, request=None):
    if not name:
        return None

    url = storage.url(name)
    if request and url.startswith('/'):
        return request.build_absolute_uri(url)

    return url


class UserProfileSerializer(serializers.ModelSerializer):
    profile_picture = AbsoluteImageUrlField(required=False, allow_null=True)
    profile_picture_variants = serializers.SerializerMethodField()
    remove_profile_picture = serializers.BooleanField(write_only=True, required=False, default=False)
    user = UserSerializer(read_only=True)
    first_name = serializers.CharField(max_length=150, write_only=True, required=False, allow_blank=True)
    last_name = serializers.CharField(max_length=150, write_only=True, required=False, allow_blank=True)

    class Meta:
        model = UserProfile
        fields = (
            'id',
            'user',
            'first_name',
            'last_name',
            'gender',
            'date_of_birth',
            'time_of_birth',
            'place_of_birth',
            'latitude',
            'longitude',
            'timezone',
            'profile_picture',
            'profile_picture_variants',
            'remove_profile_picture',
            'public_match',
            'created_at',
            'updated_at',
        )
        read_only_fields = ('id', 'user', 'created_at', 'updated_at')

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data['first_name'] = instance.user.first_name
        data['last_name'] = instance.user.last_name
        return data

    def validate_first_name(self, value):
        value = value.strip()
        return value

    def validate_last_name(self, value):
        value = value.strip()
        return value

    def validate_profile_picture(self, value):
        if not value:
            return value

        if value.size > MAX_PROFILE_PICTURE_BYTES:
            raise serializers.ValidationError('Profile picture must be 4 MB or smaller.')

        content_type = getattr(value, 'content_type', None)
        if content_type not in ALLOWED_PROFILE_PICTURE_TYPES:
            raise serializers.ValidationError('Profile picture must be a JPEG, PNG, or WebP image.')

        width = getattr(value, 'image', None).width if getattr(value, 'image', None) else None
        height = getattr(value, 'image', None).height if getattr(value, 'image', None) else None
        if not width or not height:
            raise serializers.ValidationError('Uploaded file is not a valid image.')

        if width < MIN_PROFILE_PICTURE_DIMENSION or height < MIN_PROFILE_PICTURE_DIMENSION:
            raise serializers.ValidationError(
                f'Profile picture must be at least 200 pixels on each side. Uploaded image is {width}x{height} pixels.'
            )

        if width > MAX_PROFILE_PICTURE_DIMENSION or height > MAX_PROFILE_PICTURE_DIMENSION:
            raise serializers.ValidationError(
                f'Profile picture must be at most 4000 pixels on each side. Uploaded image is {width}x{height} pixels.'
            )

        aspect_ratio = width / height
        if not (MIN_PROFILE_PICTURE_ASPECT_RATIO <= aspect_ratio <= MAX_PROFILE_PICTURE_ASPECT_RATIO):
            raise serializers.ValidationError(
                f'Profile picture can be portrait, square, or moderately landscape, but not extremely narrow or wide. '
                f'Uploaded image is {width}x{height} pixels.'
            )

        return value

    def get_profile_picture_variants(self, instance):
        storage = instance.profile_picture.storage if instance.profile_picture else None
        request = self.context.get('request')

        if not storage:
            return {
                'original': None,
                'thumb': None,
                'card': None,
                'profile': None,
            }

        return {
            'original': build_storage_url(storage, instance.profile_picture.name, request),
            'thumb': build_storage_url(storage, instance.profile_picture_thumb, request),
            'card': build_storage_url(storage, instance.profile_picture_card, request),
            'profile': build_storage_url(storage, instance.profile_picture_profile, request),
        }

    def create(self, validated_data):
        remove_profile_picture = validated_data.pop('remove_profile_picture', False)
        user_data = {
            'first_name': validated_data.pop('first_name', None),
            'last_name': validated_data.pop('last_name', None),
        }
        if remove_profile_picture:
            validated_data['profile_picture'] = None
        self._set_timezone(validated_data)
        profile = UserProfile.objects.create(**validated_data)
        if profile.profile_picture:
            self._generate_profile_picture_variants(profile)
        self._update_user(profile.user, user_data)
        return profile

    def update(self, instance, validated_data):
        remove_profile_picture = validated_data.pop('remove_profile_picture', False)
        user_data = {}
        if 'first_name' in validated_data:
            user_data['first_name'] = validated_data.pop('first_name')
        if 'last_name' in validated_data:
            user_data['last_name'] = validated_data.pop('last_name')
        self._update_user(instance.user, user_data)
        self._set_timezone(validated_data, instance=instance)

        current_picture_name = instance.profile_picture.name if instance.profile_picture else None
        current_variant_names = [
            instance.profile_picture_thumb,
            instance.profile_picture_card,
            instance.profile_picture_profile,
        ]
        next_picture = validated_data.get('profile_picture')
        picture_storage = instance.profile_picture.storage if instance.profile_picture else None
        should_replace_picture = bool(next_picture)

        if remove_profile_picture:
            validated_data['profile_picture'] = None
            validated_data['profile_picture_thumb'] = ''
            validated_data['profile_picture_card'] = ''
            validated_data['profile_picture_profile'] = ''

        updated_instance = super().update(instance, validated_data)

        if should_replace_picture and updated_instance.profile_picture:
            self._generate_profile_picture_variants(updated_instance)

        if current_picture_name and picture_storage and (remove_profile_picture or should_replace_picture):
            picture_storage.delete(current_picture_name)
            self._delete_variant_files(picture_storage, current_variant_names)

        return updated_instance

    def _delete_variant_files(self, storage, names):
        for name in names:
            if name:
                storage.delete(name)

    def _generate_profile_picture_variants(self, instance):
        if not instance.profile_picture:
            return

        storage = instance.profile_picture.storage
        picture_path = PurePosixPath(instance.profile_picture.name)
        variant_values = {}

        with instance.profile_picture.open('rb') as picture_file:
            image = Image.open(picture_file)
            image = ImageOps.exif_transpose(image)
            image = image.convert('RGB')

            for variant_name, size in PROFILE_PICTURE_VARIANT_SPECS.items():
                variant_image = ImageOps.fit(image.copy(), size, method=Image.Resampling.LANCZOS)
                buffer = BytesIO()
                variant_image.save(buffer, format='WEBP', quality=82, optimize=True)
                buffer.seek(0)

                variant_path = picture_path.with_name(f'{picture_path.stem}_{variant_name}.webp').as_posix()
                saved_name = storage.save(variant_path, ContentFile(buffer.read()))
                variant_values[f'profile_picture_{variant_name}'] = saved_name

        for field_name, value in variant_values.items():
            setattr(instance, field_name, value)

        instance.save(update_fields=list(variant_values.keys()))

    def _set_timezone(self, validated_data, instance=None):
        latitude = validated_data.get('latitude')
        longitude = validated_data.get('longitude')
        fallback_timezone = validated_data.get('timezone')

        if instance is not None:
            if latitude is None:
                latitude = instance.latitude
            if longitude is None:
                longitude = instance.longitude
            if fallback_timezone is None:
                fallback_timezone = instance.timezone

        validated_data['timezone'] = AstrologyService._get_timezone_name(
            latitude=latitude,
            longitude=longitude,
            fallback_timezone=fallback_timezone,
        )

    def _update_user(self, user, user_data):
        changed_fields = []
        for field in ('first_name', 'last_name'):
            if user_data.get(field) is not None:
                setattr(user, field, user_data[field])
                changed_fields.append(field)

        if changed_fields:
            user.save(update_fields=changed_fields)


class UserMatchPreferenceSerializer(serializers.ModelSerializer):
    user = UserSerializer(read_only=True)
    public_match_criteria = serializers.DictField(read_only=True)
    compatibility_weights = serializers.DictField(read_only=True)

    class Meta:
        model = UserMatchPreference
        fields = (
            'id',
            'user',
            'preferred_gender',
            'preferred_age_min',
            'preferred_age_max',
            'preferred_relationship_intent',
            'preferred_marital_status',
            'modern_methods',
            'karmic_glue',
            'ancient_methods',
            'deal_maker',
            'sizzle',
            'public_match_criteria',
            'compatibility_weights',
            'created_at',
            'updated_at',
        )
        read_only_fields = ('id', 'user', 'public_match_criteria', 'compatibility_weights', 'created_at', 'updated_at')

    def validate(self, attrs):
        instance = self.instance
        min_age = attrs.get('preferred_age_min', getattr(instance, 'preferred_age_min', None))
        max_age = attrs.get('preferred_age_max', getattr(instance, 'preferred_age_max', None))

        if min_age is not None and max_age is not None and min_age > max_age:
            raise serializers.ValidationError({
                'preferred_age_min': 'Preferred minimum age cannot be greater than preferred maximum age.'
            })

        return attrs


class UserMatchProfileSerializer(serializers.ModelSerializer):
    profile_picture = AbsoluteImageUrlField(read_only=True)
    profile_picture_variants = serializers.SerializerMethodField()
    first_name = serializers.CharField(source='user.first_name', read_only=True)
    last_name = serializers.CharField(source='user.last_name', read_only=True)

    class Meta:
        model = UserProfile
        fields = (
            'id',
            'first_name',
            'last_name',
            'place_of_birth',
            'profile_picture',
            'profile_picture_variants',
            'public_match',
        )
        read_only_fields = fields

    def get_profile_picture_variants(self, instance):
        return UserProfileSerializer(instance, context=self.context).data['profile_picture_variants']


class UserMatchSerializer(serializers.ModelSerializer):
    matched_user = UserMatchProfileSerializer(read_only=True)

    class Meta:
        model = UserMatch
        fields = ('id', 'matched_user')
        read_only_fields = fields


class UserConnectionRequestSerializer(serializers.Serializer):
    matched_user_profile_id = serializers.IntegerField()


class UserConnectionProfileSerializer(serializers.ModelSerializer):
    profile_picture = AbsoluteImageUrlField(read_only=True)
    profile_picture_variants = serializers.SerializerMethodField()
    first_name = serializers.CharField(source='user.first_name', read_only=True)
    last_name = serializers.CharField(source='user.last_name', read_only=True)

    class Meta:
        model = UserProfile
        fields = ('id', 'first_name', 'last_name', 'place_of_birth', 'profile_picture', 'profile_picture_variants')

    def get_profile_picture_variants(self, instance):
        return UserProfileSerializer(instance, context=self.context).data['profile_picture_variants']


class UserConnectionSerializer(serializers.ModelSerializer):
    requester = UserConnectionProfileSerializer(read_only=True)
    receiver = UserConnectionProfileSerializer(read_only=True)
    other_user = serializers.SerializerMethodField()

    class Meta:
        model = UserConnection
        fields = (
            'id',
            'requester',
            'receiver',
            'other_user',
            'status',
            'requested_at',
            'responded_at',
            'updated_at',
        )
        read_only_fields = fields

    def get_other_user(self, obj):
        request = self.context.get('request')
        if not request or not request.user.is_authenticated:
            return None

        current_profile = getattr(request.user, 'astro_profile', None)
        if not current_profile:
            return None

        other = obj.receiver if obj.requester_id == current_profile.id else obj.requester
        return UserConnectionProfileSerializer(other, context=self.context).data


MAX_CHAT_MESSAGE_LENGTH = 4000


class ChatMessageSerializer(serializers.ModelSerializer):
    sender_user_id = serializers.IntegerField(source='sender.user_id', read_only=True)
    receiver_user_id = serializers.IntegerField(source='receiver.user_id', read_only=True)

    class Meta:
        model = ChatMessage
        fields = (
            'id',
            'conversation',
            'sender',
            'receiver',
            'sender_user_id',
            'receiver_user_id',
            'body',
            'client_message_id',
            'created_at',
            'deleted_at',
        )
        read_only_fields = fields


class ChatMessageCreateSerializer(serializers.Serializer):
    body = serializers.CharField(max_length=MAX_CHAT_MESSAGE_LENGTH, trim_whitespace=True)
    client_message_id = serializers.CharField(max_length=64, required=False, allow_blank=False)

    def validate_body(self, value):
        if not value:
            raise serializers.ValidationError('Message body cannot be empty.')
        return value.replace('\r\n', '\n').replace('\r', '\n')


class ChatConversationSerializer(serializers.ModelSerializer):
    other_user = serializers.SerializerMethodField()
    last_message = ChatMessageSerializer(read_only=True)
    unread_count = serializers.SerializerMethodField()

    class Meta:
        model = ChatConversation
        fields = (
            'id',
            'connection',
            'other_user',
            'last_message',
            'last_message_at',
            'unread_count',
            'created_at',
            'updated_at',
        )
        read_only_fields = fields

    def _current_profile(self):
        request = self.context.get('request')
        if not request or not request.user.is_authenticated:
            return None
        return getattr(request.user, 'astro_profile', None)

    def get_other_user(self, obj):
        current_profile = self._current_profile()
        if not current_profile:
            return None
        other = obj.other_profile(current_profile)
        if not other:
            return None
        return UserConnectionProfileSerializer(other, context=self.context).data

    def get_unread_count(self, obj):
        current_profile = self._current_profile()
        if not current_profile:
            return 0
        return obj.unread_count_for(current_profile)


class PrivatePersonSerializer(serializers.ModelSerializer):
    class Meta:
        model = PrivatePerson
        fields = ('id', 'name', 'gender', 'nickname', 'notes', 'date_of_birth', 'time_of_birth', 'place_of_birth', 'latitude', 'longitude', 'timezone', 'created_at', 'updated_at')
        read_only_fields = ('id', 'created_at', 'updated_at')

    def create(self, validated_data):
        self._set_timezone(validated_data)
        return super().create(validated_data)

    def update(self, instance, validated_data):
        self._set_timezone(validated_data, instance=instance)
        return super().update(instance, validated_data)

    def _set_timezone(self, validated_data, instance=None):
        latitude = validated_data.get('latitude')
        longitude = validated_data.get('longitude')
        fallback_timezone = validated_data.get('timezone')

        if instance is not None:
            if latitude is None:
                latitude = instance.latitude
            if longitude is None:
                longitude = instance.longitude
            if fallback_timezone is None:
                fallback_timezone = instance.timezone

        validated_data['timezone'] = AstrologyService._get_timezone_name(
            latitude=latitude,
            longitude=longitude,
            fallback_timezone=fallback_timezone,
        )
        

class CompatibilityRequestSerializer(serializers.Serializer):
    matched_user_id           = serializers.IntegerField(required=False)
    matched_private_person_id = serializers.IntegerField(required=False)
    force_refresh             = serializers.BooleanField(default=False, required=False)
    def validate(self, data):
        has_user    = bool(data.get('matched_user_id'))
        has_private = bool(data.get('matched_private_person_id'))
        if has_user == has_private:
            raise serializers.ValidationError("Provide exactly one of 'matched_user_id' or 'matched_private_person_id'.")
        return data


MAX_SEARIE_MESSAGE_LENGTH = 4000


class SearieConversationCreateSerializer(serializers.Serializer):
    compatibility_score_id = serializers.IntegerField()
    relationship_context = serializers.ChoiceField(
        choices=SearieConversation.CONTEXT_CHOICES, default='prospective', required=False,
    )
    relationship_notes = serializers.CharField(max_length=2000, required=False, allow_blank=True, trim_whitespace=True)


class SearieMessageCreateSerializer(serializers.Serializer):
    content = serializers.CharField(max_length=MAX_SEARIE_MESSAGE_LENGTH, trim_whitespace=True)

    def validate_content(self, value):
        if not value:
            raise serializers.ValidationError('Message content cannot be empty.')
        return value.replace('\r\n', '\n').replace('\r', '\n')


class SearieMessageSerializer(serializers.ModelSerializer):
    class Meta:
        model = SearieMessage
        fields = ('id', 'role', 'content', 'created_at')
        read_only_fields = fields


class SearieConversationSerializer(serializers.ModelSerializer):
    messages = serializers.SerializerMethodField()

    class Meta:
        model = SearieConversation
        fields = ('id', 'compatibility_score', 'relationship_context', 'relationship_notes', 'messages', 'created_at', 'updated_at')
        read_only_fields = ('id', 'compatibility_score', 'messages', 'created_at', 'updated_at')

    def get_messages(self, obj):
        return SearieMessageSerializer(obj.messages.filter(is_internal=False), many=True).data

class CompatibilityParameterSerializer(serializers.ModelSerializer):
    class Meta:
        model = CompatibilityParameter
        fields = ('key', 'label', 'is_free', 'order')


class UserPlanSerializer(serializers.ModelSerializer):
    total_credits  = serializers.IntegerField(read_only=True)
    is_paid_session = serializers.BooleanField(read_only=True)

    class Meta:
        model = UserPlan
        fields = ('free_credits', 'paid_credits', 'total_credits', 'is_paid_session', 'updated_at')


class PaymentRecordSerializer(serializers.ModelSerializer):
    class Meta:
        model = PaymentRecord
        fields = ('id', 'amount_usd', 'credits_purchased', 'status', 'payment_reference', 'created_at', 'completed_at')
        read_only_fields = ('id', 'amount_usd', 'credits_purchased', 'status', 'created_at', 'completed_at')


class PurchaseCreditsSerializer(serializers.Serializer):
    """Backward-compatible manual purchase confirmation payload."""
    payment_reference = serializers.CharField(max_length=255)


class CheckoutSessionConfirmSerializer(serializers.Serializer):
    """Request body for confirming a Stripe Checkout session."""
    session_id = serializers.CharField(max_length=255)

class ParameterResultSerializer(serializers.Serializer):
    """Single parameter in a compatibility result."""
    key    = serializers.CharField()
    label  = serializers.CharField()
    score  = serializers.FloatField(allow_null=True)
    locked = serializers.BooleanField()


def _compatibility_parameters(score, *, is_paid, lustr_scores=None):
    result = []
    for param in CompatibilityParameter.objects.filter(is_active=True):
        locked = not (param.is_free or is_paid)
        if lustr_scores is not None and param.key in lustr_scores:
            value = lustr_scores[param.key]
        else:
            value = getattr(score, param.key, None)
        result.append({
            'key': param.key,
            'label': param.label,
            'score': None if locked else value,
            'locked': locked,
        })
    return result


class CompatibilityScoreSerializer(serializers.ModelSerializer):
    # matched_user_email           = serializers.EmailField(source='matched_user.user.email', read_only=True)
    matched_user_name            = serializers.SerializerMethodField()
    matched_user_profile_picture = AbsoluteImageUrlField(source='matched_user.profile_picture', read_only=True)
    matched_user_profile_picture_variants = serializers.SerializerMethodField()
    # matched_private_person_name  = serializers.CharField(source='matched_private_person.name', read_only=True)
    is_private_match             = serializers.BooleanField(read_only=True)
    parameters                   = serializers.SerializerMethodField()
    upgrade_required             = serializers.SerializerMethodField()

    class Meta:
        model = CompatibilityScore
        fields = (
            'id', 'user',
            'matched_user', 'matched_user_name', 'matched_user_profile_picture',
            'matched_user_profile_picture_variants',
            'matched_private_person',
            'is_private_match',
            'is_paid',
            'overall_score',
            'parameters',
            'description',
            'upgrade_required',
            'created_at', 'updated_at',
        )
        read_only_fields = ('id', 'api_response', 'created_at', 'updated_at')

    def get_matched_user_name(self, obj):
        if obj.is_private_match():
            return obj.matched_private_person.name if obj.matched_private_person else None
        if not obj.matched_user:
            return None
        user = obj.matched_user.user
        return user.get_full_name() or user.username or user.email

    def get_matched_user_profile_picture_variants(self, obj):
        if not obj.matched_user:
            return None
        return UserProfileSerializer(obj.matched_user, context=self.context).data['profile_picture_variants']

    def get_parameters(self, obj):
        return _compatibility_parameters(
            obj, is_paid=obj.is_paid, lustr_scores=lustr_parameter_scores(obj.api_response),
        )

    def get_upgrade_required(self, obj):
        return not obj.is_paid

    def get_credits_remaining(self, obj):
        request = self.context.get('request')
        if request and hasattr(request.user, 'plan'):
            return request.user.plan.total_credits
        return 0


class CompatibilityTransactionSerializer(serializers.ModelSerializer):
    matched_user_name = serializers.SerializerMethodField()
    matched_user_profile_picture = AbsoluteImageUrlField(source='matched_user.profile_picture', read_only=True)
    matched_user_profile_picture_variants = serializers.SerializerMethodField()
    is_private_match = serializers.SerializerMethodField()
    parameters = serializers.SerializerMethodField()
    upgrade_required = serializers.SerializerMethodField()

    class Meta:
        model = CompatibilityTransaction
        fields = (
            'id', 'user',
            'matched_user', 'matched_user_name', 'matched_user_profile_picture',
            'matched_user_profile_picture_variants',
            'matched_private_person',
            'compatibility_score',
            'is_private_match',
            'credit_type',
            'is_paid',
            'overall_score',
            'credits_remaining_after',
            'parameters',
            'description',
            'upgrade_required',
            'created_at',
        )
        read_only_fields = fields

    def get_matched_user_name(self, obj):
        if obj.matched_private_person:
            return obj.matched_private_person.name
        if not obj.matched_user:
            return None
        user = obj.matched_user.user
        return user.get_full_name() or user.username or user.email

    def get_matched_user_profile_picture_variants(self, obj):
        if not obj.matched_user:
            return None
        return UserProfileSerializer(obj.matched_user, context=self.context).data['profile_picture_variants']

    def get_is_private_match(self, obj):
        return obj.matched_private_person is not None

    def get_parameters(self, obj):
        score = obj.compatibility_score
        lustr_scores = lustr_parameter_scores(obj.api_response)
        if lustr_scores is not None:
            return _compatibility_parameters(score, is_paid=obj.is_paid, lustr_scores=lustr_scores)
        if score is None:
            return []
        return CompatibilityScoreSerializer(score, context=self.context).data.get('parameters', [])

    def get_upgrade_required(self, obj):
        return not obj.is_paid
