from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from rest_framework import viewsets, status, generics
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.throttling import UserRateThrottle
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView
from django.contrib.auth.password_validation import validate_password
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.mail import EmailMultiAlternatives
from django.db import IntegrityError
from django.db import transaction as db_transaction
from django.db.models import Case, Exists, F, IntegerField, OuterRef, Q, Sum, When
from django.shortcuts import get_object_or_404
from django.utils.html import escape
from django.utils import timezone
from .models import UserPlan, PaymentRecord, FeatureFlag, CompatibilityParameter
from .models import UserProfile, UserMatchPreference, UserMatch, UserConnection, PrivatePerson, CompatibilityScore, CompatibilityTransaction, AuthActionToken, ChatConversation, ChatMessage, SearieConversation, SearieMessage
from .serializers import (
    RegisterSerializer, UserProfileSerializer, UserMatchPreferenceSerializer, PrivatePersonSerializer,
    UserMatchSerializer, UserConnectionSerializer, UserConnectionRequestSerializer,
    CompatibilityScoreSerializer, CompatibilityRequestSerializer,
    CompatibilityTransactionSerializer,
    ChatConversationSerializer, ChatMessageSerializer, ChatMessageCreateSerializer,
    SearieConversationCreateSerializer, SearieConversationSerializer, SearieMessageCreateSerializer, SearieMessageSerializer,
)
from .serializers import (
    CheckoutSessionConfirmSerializer,
    PaymentRecordSerializer,
    CompatibilityParameterSerializer,
    PurchaseCreditsSerializer,
)
from .serializers import EmailTokenObtainPairSerializer
from .serializers import VerifyEmailSerializer, EmailAddressSerializer, ResetPasswordSerializer
from .astrology_service import AstrologyService
from .searie.payload import build_searie_payload
from .searie.service import DEFAULT_OPENER, SearieProviderError, reply as searie_reply, summarize as summarize_searie_context
from .stripe import (
    finalize_checkout_session,
    get_checkout_urls,
    get_stripe_client,
    mark_payment_record_failed,
)
import logging
logger = logging.getLogger(__name__)
User = get_user_model()


class SearieRateThrottle(UserRateThrottle):
    scope = 'searie'


def store_searie_usage(message, provider_response):
    message.input_tokens = provider_response.input_tokens
    message.cache_read_input_tokens = provider_response.cache_read_input_tokens
    message.cache_creation_input_tokens = provider_response.cache_creation_input_tokens
    message.output_tokens = provider_response.output_tokens
    message.estimated_cost_usd = provider_response.estimated_cost_usd
    message.save(update_fields=[
        'input_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens', 'output_tokens',
        'estimated_cost_usd',
    ])


def searie_context_for_reply(conversation):
    """Return compact memory plus recent turns, preserving the full transcript in DB."""
    messages = list(conversation.messages.order_by('created_at', 'id'))
    recent_limit = max(2, settings.SEARIE_RECENT_MESSAGE_LIMIT)
    recent_start = max(0, len(messages) - recent_limit)
    # Anthropic histories must begin with a user turn. Keep its paired context.
    if recent_start and messages[recent_start].role != 'user':
        recent_start -= 1
    older_messages = messages[:recent_start]
    last_summarized_id = conversation.summary_through_message_id or 0
    unsummarized = [message for message in older_messages if message.id > last_summarized_id]

    summary_updated = False
    if len(unsummarized) >= settings.SEARIE_SUMMARY_TRIGGER_MESSAGES:
        summary_response = summarize_searie_context(
            previous_summary=conversation.context_summary,
            messages=[{'role': message.role, 'content': message.content} for message in unsummarized],
        )
        conversation.context_summary = summary_response.text
        conversation.summary_through_message_id = older_messages[-1].id
        conversation.save(update_fields=['context_summary', 'summary_through_message_id', 'updated_at'])
        summary_updated = True

    # Turns not yet folded into memory remain verbatim, so no information is
    # lost between periodic summary refreshes.
    history_messages = messages[recent_start:]
    if conversation.context_summary and unsummarized and not summary_updated:
        history_messages = unsummarized + history_messages

    return (
        conversation.context_summary,
        [{'role': message.role, 'content': message.content} for message in history_messages],
    )


def chat_user_group_name(user_id):
    return f'chat_user_{user_id}'


def publish_chat_event(user_ids, payload):
    try:
        from asgiref.sync import async_to_sync
        from channels.layers import get_channel_layer
    except ImportError:
        return

    channel_layer = get_channel_layer()
    if channel_layer is None:
        return

    for user_id in set(user_ids):
        try:
            async_to_sync(channel_layer.group_send)(
                chat_user_group_name(user_id),
                {
                    'type': 'chat.message',
                    'payload': payload,
                },
            )
        except Exception as exc:
            logger.warning("Failed to publish chat event for user %s: %s", user_id, exc)


def get_or_create_chat_conversation(connection):
    low_id, high_id = sorted((connection.requester_id, connection.receiver_id))
    return ChatConversation.objects.get_or_create(
        connection=connection,
        defaults={
            'user_a_id': low_id,
            'user_b_id': high_id,
        },
    )


def send_auth_action_email(user, token_record):
    base_url = settings.FRONTEND_BASE_URL.rstrip('/')
    if token_record.purpose == AuthActionToken.PURPOSE_EMAIL_VERIFICATION:
        path = settings.EMAIL_VERIFICATION_PATH
        subject = 'Verify your Matchmaking account'
        action_text = 'verify your email address'
        title = 'Confirm your email address'
        intro = 'Thanks for joining Matchmaking. Verify your email to activate your account and start exploring compatibility insights.'
        button_label = 'Verify email address'
    else:
        path = settings.PASSWORD_RESET_PATH
        subject = 'Reset your Matchmaking password'
        action_text = 'reset your password'
        title = 'Reset your password'
        intro = 'We received a request to reset your Matchmaking password. Use the button below to choose a new one.'
        button_label = 'Reset password'

    action_url = f"{base_url}{path}?token={token_record.token}"
    print(f"Sending email to {user.email} with action URL: {action_url}")  # Debug print
    message = (
        f"Hello,\n\n"
        f"Use the link below to {action_text}:\n"
        f"{action_url}\n\n"
        f"This link expires at {token_record.expires_at.isoformat()}.\n"
    )
    html_message = f"""
<!doctype html>
<html lang="en">
  <body style="margin:0;padding:0;background-color:#f6efe8;font-family:Arial,sans-serif;color:#241815;">
    <div style="margin:0 auto;max-width:640px;padding:32px 20px;">
      <div style="background:linear-gradient(135deg,#901214 0%,#a22e34 58%,#7f533e 100%);border-radius:28px;padding:40px 32px;color:#ffffff;box-shadow:0 24px 60px rgba(36,24,21,0.18);">
        <div style="font-size:12px;letter-spacing:0.28em;text-transform:uppercase;font-weight:700;color:#f5d5c8;">Matchmaking</div>
        <h1 style="margin:20px 0 12px;font-size:34px;line-height:1.1;font-weight:700;">{escape(title)}</h1>
        <p style="margin:0;font-size:16px;line-height:1.7;color:rgba(255,255,255,0.82);">{escape(intro)}</p>
      </div>
      <div style="margin-top:-18px;background:#fffaf7;border:1px solid #efd6ca;border-radius:24px;padding:32px;box-shadow:0 18px 40px rgba(36,24,21,0.08);">
        <p style="margin:0 0 18px;font-size:15px;line-height:1.7;color:#5c4038;">Hello,</p>
        <p style="margin:0 0 24px;font-size:15px;line-height:1.7;color:#5c4038;">
          Click the button below to {escape(action_text)}.
        </p>
        <div style="margin:0 0 24px;">
          <a href="{escape(action_url)}" style="display:inline-block;background:#901214;border-radius:999px;padding:14px 24px;color:#ffffff;font-size:15px;font-weight:700;line-height:1;text-decoration:none;">
            {escape(button_label)}
          </a>
        </div>
        <p style="margin:0 0 12px;font-size:14px;line-height:1.7;color:#5c4038;">
          If the button does not work, copy and paste this link into your browser:
        </p>
        <p style="margin:0 0 20px;word-break:break-word;">
          <a href="{escape(action_url)}" style="color:#901214;text-decoration:none;">{escape(action_url)}</a>
        </p>
        <p style="margin:0;font-size:13px;line-height:1.7;color:#7b645d;">
          This link expires at {escape(token_record.expires_at.isoformat())}.
        </p>
      </div>
    </div>
  </body>
</html>
"""
    email = EmailMultiAlternatives(
        subject,
        message,
        settings.DEFAULT_FROM_EMAIL,
        [user.email],
    )
    email.attach_alternative(html_message, 'text/html')
    email.send(fail_silently=False)


def issue_and_send_token(user, purpose):
    if purpose == AuthActionToken.PURPOSE_EMAIL_VERIFICATION:
        lifetime = settings.EMAIL_VERIFICATION_TOKEN_LIFETIME
    else:
        lifetime = settings.PASSWORD_RESET_TOKEN_LIFETIME
    token_record = AuthActionToken.issue_token(user=user, purpose=purpose, lifetime=lifetime)
    send_auth_action_email(user, token_record)
    return token_record

class RegisterView(generics.CreateAPIView):
    serializer_class = RegisterSerializer
    permission_classes = [AllowAny]

    def perform_create(self, serializer):
        user = serializer.save()
        issue_and_send_token(user, AuthActionToken.PURPOSE_EMAIL_VERIFICATION)


class LoginView(TokenObtainPairView):
    serializer_class = EmailTokenObtainPairSerializer


class LogoutView(generics.GenericAPIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        try:
            refresh_token = request.data['refresh']
            token = RefreshToken(refresh_token)
            token.blacklist()
            return Response({'detail': 'Logged out successfully.'}, status=status.HTTP_200_OK)
        except Exception:
            return Response({'error': 'Invalid token.'}, status=status.HTTP_400_BAD_REQUEST)


class ChangePasswordView(generics.GenericAPIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        user = request.user
        old_password = request.data.get('old_password')
        new_password = request.data.get('new_password')

        if not old_password or not new_password:
            return Response({'error': 'Both old_password and new_password are required.'}, status=status.HTTP_400_BAD_REQUEST)

        if not user.check_password(old_password):
            return Response({'error': 'Old password is incorrect.'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            validate_password(new_password, user)
        except Exception as e:
            return Response({'error': list(e)}, status=status.HTTP_400_BAD_REQUEST)

        user.set_password(new_password)
        user.save()
        return Response({'detail': 'Password changed successfully.'}, status=status.HTTP_200_OK)


class VerifyEmailView(generics.GenericAPIView):
    serializer_class = VerifyEmailSerializer
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        record = serializer.validated_data['record']
        user = record.user
        if not user.is_active:
            user.is_active = True
            user.save(update_fields=['is_active'])
        record.mark_used()
        return Response({'detail': 'Email verified successfully.'}, status=status.HTTP_200_OK)


class ResendVerificationView(generics.GenericAPIView):
    serializer_class = EmailAddressSerializer
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data['email']
        user = User.objects.filter(email__iexact=email).first()
        if user and not user.is_active:
            issue_and_send_token(user, AuthActionToken.PURPOSE_EMAIL_VERIFICATION)
        return Response(
            {'detail': 'If the account exists and is unverified, a verification email has been sent.'},
            status=status.HTTP_200_OK,
        )


class ForgotPasswordView(generics.GenericAPIView):
    serializer_class = EmailAddressSerializer
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data['email']
        user = User.objects.filter(email__iexact=email, is_active=True).first()
        if user:
            issue_and_send_token(user, AuthActionToken.PURPOSE_PASSWORD_RESET)
        return Response(
            {'detail': 'If the account exists, a password reset email has been sent.'},
            status=status.HTTP_200_OK,
        )


class ResetPasswordView(generics.GenericAPIView):
    serializer_class = ResetPasswordSerializer
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        record = serializer.validated_data['record']
        user = record.user
        user.set_password(serializer.validated_data['new_password'])
        user.save(update_fields=['password'])
        record.mark_used()
        AuthActionToken.objects.filter(
            user=user,
            purpose=AuthActionToken.PURPOSE_PASSWORD_RESET,
            used_at__isnull=True,
        ).exclude(pk=record.pk).delete()
        return Response({'detail': 'Password reset successfully.'}, status=status.HTTP_200_OK)

class UserProfileViewSet(viewsets.ModelViewSet):
    serializer_class = UserProfileSerializer
    permission_classes = [IsAuthenticated]
    def get_queryset(self):
        return UserProfile.objects.filter(user=self.request.user)
    def perform_create(self, serializer):
        serializer.save(user=self.request.user)
    @action(detail=False, methods=['get', 'post', 'put', 'patch'])
    def me(self, request):
        try:
            profile = UserProfile.objects.get(user=request.user)
        except UserProfile.DoesNotExist:
            profile = None
        if request.method == 'GET':
            if not profile:
                return Response({'detail': 'Profile not found.'}, status=status.HTTP_404_NOT_FOUND)
            return Response(self.get_serializer(profile).data)
        serializer = self.get_serializer(
            profile,
            data=request.data,
            partial=request.method in ('PUT', 'PATCH'),
        )
        serializer.is_valid(raise_exception=True)
        serializer.save(user=request.user)
        return Response(serializer.data, status=status.HTTP_200_OK if profile else status.HTTP_201_CREATED)

class PrivatePersonViewSet(viewsets.ModelViewSet):
    serializer_class = PrivatePersonSerializer
    permission_classes = [IsAuthenticated]
    def get_queryset(self):
        return PrivatePerson.objects.filter(owner=self.request.user)
    def perform_create(self, serializer):
        serializer.save(owner=self.request.user)


class UserMatchPreferenceViewSet(viewsets.ModelViewSet):
    serializer_class = UserMatchPreferenceSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return UserMatchPreference.objects.filter(user=self.request.user)

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)

    @action(detail=False, methods=['get', 'post', 'put', 'patch'])
    def me(self, request):
        try:
            preferences = UserMatchPreference.objects.get(user=request.user)
        except UserMatchPreference.DoesNotExist:
            preferences = None

        if request.method == 'GET':
            if not preferences:
                return Response({'detail': 'Match preferences not found.'}, status=status.HTTP_404_NOT_FOUND)
            return Response(UserMatchPreferenceSerializer(preferences).data)

        serializer = UserMatchPreferenceSerializer(
            preferences,
            data=request.data,
            partial=request.method in ('PUT', 'PATCH'),
        )
        serializer.is_valid(raise_exception=True)
        serializer.save(user=request.user)
        return Response(serializer.data, status=status.HTTP_200_OK if preferences else status.HTTP_201_CREATED)

    @action(detail=False, methods=['get'])
    def matches(self, request):
        preferences = get_object_or_404(UserMatchPreference, user=request.user)
        try:
            limit = min(int(request.query_params.get('limit', 20)), 100)
        except ValueError:
            return Response({'error': 'limit must be an integer.'}, status=status.HTTP_400_BAD_REQUEST)

        if limit < 1:
            return Response({'error': 'limit must be greater than zero.'}, status=status.HTTP_400_BAD_REQUEST)

        candidates = preferences.apply_to_profiles(
            UserProfile.objects.select_related('user', 'user__match_preferences')
        )[:limit]
        return Response(UserProfileSerializer(candidates, many=True).data)


class UserMatchViewSet(viewsets.ViewSet):
    permission_classes = [IsAuthenticated]

    def list(self, request):
        profile = get_object_or_404(UserProfile, user=self.request.user)
        existing_connections = UserConnection.objects.filter(
            Q(requester=profile, receiver=OuterRef('matched_user')) |
            Q(requester=OuterRef('matched_user'), receiver=profile)
        )
        matches = (
            UserMatch.objects
            .filter(user=profile)
            .annotate(has_existing_connection=Exists(existing_connections))
            .filter(has_existing_connection=False)
            .select_related('matched_user__user')
            .order_by('?')[:3]
        )
        return Response(UserMatchSerializer(matches, many=True).data)


class UserConnectionViewSet(viewsets.ViewSet):
    permission_classes = [IsAuthenticated]

    def _current_profile(self, request):
        return get_object_or_404(UserProfile, user=request.user)

    def _base_queryset(self, profile):
        return (
            UserConnection.objects
            .filter(Q(requester=profile) | Q(receiver=profile))
            .select_related('requester__user', 'receiver__user')
            .order_by('-updated_at')
        )

    def _serialize(self, connection, request, status_code=status.HTTP_200_OK):
        serializer = UserConnectionSerializer(connection, context={'request': request})
        return Response(serializer.data, status=status_code)

    def list(self, request):
        profile = self._current_profile(request)
        queryset = self._base_queryset(profile)

        connection_status = request.query_params.get('status')
        if connection_status:
            valid_statuses = {choice[0] for choice in UserConnection.STATUS_CHOICES}
            if connection_status not in valid_statuses:
                return Response({'error': 'Invalid connection status.'}, status=status.HTTP_400_BAD_REQUEST)
            queryset = queryset.filter(status=connection_status)

        role = request.query_params.get('role')
        if role == 'sent':
            queryset = queryset.filter(requester=profile)
        elif role == 'received':
            queryset = queryset.filter(receiver=profile)
        elif role:
            return Response({'error': 'role must be sent or received.'}, status=status.HTTP_400_BAD_REQUEST)

        return Response(UserConnectionSerializer(queryset, many=True, context={'request': request}).data)

    @action(detail=False, methods=['post'])
    def request(self, request):
        serializer = UserConnectionRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        requester = self._current_profile(request)
        receiver = get_object_or_404(UserProfile, id=serializer.validated_data['matched_user_profile_id'])

        if requester.id == receiver.id:
            return Response({'error': 'Cannot connect with yourself.'}, status=status.HTTP_400_BAD_REQUEST)

        if not UserMatch.objects.filter(user=requester, matched_user=receiver).exists():
            return Response({'error': 'Connections can only be requested for matched users.'}, status=status.HTTP_400_BAD_REQUEST)

        low_id, high_id = sorted((requester.id, receiver.id))
        try:
            with db_transaction.atomic():
                existing = (
                    UserConnection.objects
                    .select_for_update()
                    .filter(profile_low_id=low_id, profile_high_id=high_id)
                    .select_related('requester__user', 'receiver__user')
                    .first()
                )
                if existing:
                    return self._serialize(existing, request)

                connection = UserConnection.objects.create(
                    requester=requester,
                    receiver=receiver,
                    profile_low_id=low_id,
                    profile_high_id=high_id,
                    status=UserConnection.STATUS_PENDING,
                )
        except IntegrityError:
            connection = get_object_or_404(
                UserConnection.objects.select_related('requester__user', 'receiver__user'),
                profile_low_id=low_id,
                profile_high_id=high_id,
            )
            return self._serialize(connection, request)

        return self._serialize(connection, request, status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'])
    def accept(self, request, pk=None):
        profile = self._current_profile(request)
        connection = get_object_or_404(self._base_queryset(profile), pk=pk)

        if connection.receiver_id != profile.id:
            return Response({'error': 'Only the receiver can accept this connection.'}, status=status.HTTP_403_FORBIDDEN)
        if connection.status != UserConnection.STATUS_PENDING:
            return Response({'error': 'Only pending connections can be accepted.'}, status=status.HTTP_400_BAD_REQUEST)

        connection.status = UserConnection.STATUS_ACCEPTED
        connection.responded_at = timezone.now()
        connection.save(update_fields=['status', 'responded_at', 'updated_at'])
        get_or_create_chat_conversation(connection)
        return self._serialize(connection, request)

    @action(detail=True, methods=['post'])
    def decline(self, request, pk=None):
        profile = self._current_profile(request)
        connection = get_object_or_404(self._base_queryset(profile), pk=pk)

        if connection.receiver_id != profile.id:
            return Response({'error': 'Only the receiver can decline this connection.'}, status=status.HTTP_403_FORBIDDEN)
        if connection.status != UserConnection.STATUS_PENDING:
            return Response({'error': 'Only pending connections can be declined.'}, status=status.HTTP_400_BAD_REQUEST)

        connection.status = UserConnection.STATUS_DECLINED
        connection.responded_at = timezone.now()
        connection.save(update_fields=['status', 'responded_at', 'updated_at'])
        return self._serialize(connection, request)

    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        profile = self._current_profile(request)
        connection = get_object_or_404(self._base_queryset(profile), pk=pk)

        if connection.requester_id != profile.id:
            return Response({'error': 'Only the requester can cancel this connection.'}, status=status.HTTP_403_FORBIDDEN)
        if connection.status != UserConnection.STATUS_PENDING:
            return Response({'error': 'Only pending connections can be cancelled.'}, status=status.HTTP_400_BAD_REQUEST)

        connection.status = UserConnection.STATUS_CANCELLED
        connection.responded_at = timezone.now()
        connection.save(update_fields=['status', 'responded_at', 'updated_at'])
        return self._serialize(connection, request)

    @action(detail=True, methods=['post'])
    def disconnect(self, request, pk=None):
        profile = self._current_profile(request)
        connection = get_object_or_404(self._base_queryset(profile), pk=pk)

        if connection.status != UserConnection.STATUS_ACCEPTED:
            return Response({'error': 'Only accepted connections can be disconnected.'}, status=status.HTTP_400_BAD_REQUEST)

        connection.status = UserConnection.STATUS_DISCONNECTED
        connection.save(update_fields=['status', 'updated_at'])
        return self._serialize(connection, request)

    @action(detail=False, methods=['get'])
    def pending(self, request):
        profile = self._current_profile(request)
        queryset = self._base_queryset(profile).filter(status=UserConnection.STATUS_PENDING)
        return Response(UserConnectionSerializer(queryset, many=True, context={'request': request}).data)

    @action(detail=False, methods=['get'])
    def received(self, request):
        profile = self._current_profile(request)
        queryset = self._base_queryset(profile).filter(receiver=profile, status=UserConnection.STATUS_PENDING)
        return Response(UserConnectionSerializer(queryset, many=True, context={'request': request}).data)

    @action(detail=False, methods=['get'])
    def sent(self, request):
        profile = self._current_profile(request)
        queryset = self._base_queryset(profile).filter(requester=profile, status=UserConnection.STATUS_PENDING)
        return Response(UserConnectionSerializer(queryset, many=True, context={'request': request}).data)

    @action(detail=False, methods=['get'])
    def accepted(self, request):
        profile = self._current_profile(request)
        queryset = self._base_queryset(profile).filter(status=UserConnection.STATUS_ACCEPTED)
        return Response(UserConnectionSerializer(queryset, many=True, context={'request': request}).data)


class ChatConversationViewSet(viewsets.ViewSet):
    permission_classes = [IsAuthenticated]

    def _current_profile(self, request):
        return get_object_or_404(UserProfile, user=request.user)

    def _base_queryset(self, profile):
        return (
            ChatConversation.objects
            .filter(Q(user_a=profile) | Q(user_b=profile))
            .select_related(
                'connection',
                'user_a__user',
                'user_b__user',
                'last_message__sender__user',
                'last_message__receiver__user',
            )
        )

    def _serialize(self, conversation, request, status_code=status.HTTP_200_OK):
        serializer = ChatConversationSerializer(conversation, context={'request': request})
        return Response(serializer.data, status=status_code)

    def _conversation_for_request(self, request, pk):
        profile = self._current_profile(request)
        conversation = get_object_or_404(self._base_queryset(profile), pk=pk)
        return profile, conversation

    def list(self, request):
        profile = self._current_profile(request)
        queryset = self._base_queryset(profile).order_by('-last_message_at', '-updated_at', '-id')
        return Response(ChatConversationSerializer(queryset, many=True, context={'request': request}).data)

    def retrieve(self, request, pk=None):
        _, conversation = self._conversation_for_request(request, pk)
        return self._serialize(conversation, request)

    @action(detail=False, methods=['post'], url_path=r'from-connection/(?P<connection_id>[^/.]+)')
    def from_connection(self, request, connection_id=None):
        profile = self._current_profile(request)
        connection = get_object_or_404(
            UserConnection.objects.select_related('requester__user', 'receiver__user'),
            pk=connection_id,
        )

        if profile.id not in (connection.requester_id, connection.receiver_id):
            return Response({'error': 'You are not part of this connection.'}, status=status.HTTP_403_FORBIDDEN)
        if connection.status != UserConnection.STATUS_ACCEPTED:
            return Response({'error': 'Chat is only available for accepted connections.'}, status=status.HTTP_400_BAD_REQUEST)

        conversation, created = get_or_create_chat_conversation(connection)
        conversation = self._base_queryset(profile).get(pk=conversation.pk)
        return self._serialize(conversation, request, status.HTTP_201_CREATED if created else status.HTTP_200_OK)

    @action(detail=True, methods=['get', 'post'])
    def messages(self, request, pk=None):
        profile, conversation = self._conversation_for_request(request, pk)

        if request.method == 'GET':
            try:
                limit = min(int(request.query_params.get('limit', 50)), 100)
            except ValueError:
                return Response({'error': 'limit must be an integer.'}, status=status.HTTP_400_BAD_REQUEST)
            if limit < 1:
                return Response({'error': 'limit must be greater than zero.'}, status=status.HTTP_400_BAD_REQUEST)

            messages = (
                ChatMessage.objects
                .filter(conversation=conversation, deleted_at__isnull=True)
                .select_related('sender__user', 'receiver__user')
                .order_by('-id')
            )
            before = request.query_params.get('before')
            if before:
                try:
                    messages = messages.filter(id__lt=int(before))
                except ValueError:
                    return Response({'error': 'before must be a message id.'}, status=status.HTTP_400_BAD_REQUEST)

            page = list(messages[:limit + 1])
            has_more = len(page) > limit
            page = page[:limit]
            next_before = page[-1].id if has_more and page else None
            return Response({
                'results': ChatMessageSerializer(page, many=True).data,
                'next_before': next_before,
            })

        serializer = ChatMessageCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        body = serializer.validated_data['body']
        client_message_id = serializer.validated_data.get('client_message_id')
        notify_base_payload = None
        sender_unread_count = 0
        receiver_unread_count = 0

        with db_transaction.atomic():
            locked = (
                ChatConversation.objects
                .select_for_update()
                .select_related('connection', 'user_a__user', 'user_b__user')
                .get(pk=conversation.pk)
            )
            if locked.connection.status != UserConnection.STATUS_ACCEPTED:
                return Response({'error': 'Chat is only available for accepted connections.'}, status=status.HTTP_400_BAD_REQUEST)

            receiver = locked.other_profile(profile)
            if receiver is None:
                return Response({'error': 'You are not part of this conversation.'}, status=status.HTTP_403_FORBIDDEN)

            if client_message_id:
                existing = ChatMessage.objects.filter(sender=profile, client_message_id=client_message_id).first()
                if existing:
                    return Response(ChatMessageSerializer(existing).data, status=status.HTTP_200_OK)

            message = ChatMessage.objects.create(
                conversation=locked,
                sender=profile,
                receiver=receiver,
                body=body,
                client_message_id=client_message_id,
            )

            update_fields = {
                'last_message': message,
                'last_message_at': message.created_at,
            }
            if receiver.id == locked.user_a_id:
                update_fields['user_a_unread_count'] = F('user_a_unread_count') + 1
                update_fields['user_b_last_read_message'] = message
            else:
                update_fields['user_b_unread_count'] = F('user_b_unread_count') + 1
                update_fields['user_a_last_read_message'] = message

            ChatConversation.objects.filter(pk=locked.pk).update(**update_fields)
            locked.refresh_from_db()
            message = ChatMessage.objects.select_related('sender__user', 'receiver__user').get(pk=message.pk)

            message_payload = ChatMessageSerializer(message).data
            sender_unread_count = locked.unread_count_for(profile)
            receiver_unread_count = locked.unread_count_for(receiver)
            notify_base_payload = {
                'type': 'message.created',
                'conversationId': locked.id,
                'message': message_payload,
            }

        publish_chat_event([receiver.user_id], {
            **notify_base_payload,
            'unreadCount': receiver_unread_count,
            'totalUnreadCount': total_unread_count_for_profile(receiver),
        })
        publish_chat_event([profile.user_id], {
            **notify_base_payload,
            'unreadCount': sender_unread_count,
            'totalUnreadCount': total_unread_count_for_profile(profile),
        })
        return Response(ChatMessageSerializer(message).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'])
    def read(self, request, pk=None):
        profile, conversation = self._conversation_for_request(request, pk)

        with db_transaction.atomic():
            locked = ChatConversation.objects.select_for_update().get(pk=conversation.pk)
            latest_message_id = locked.last_message_id
            if profile.id == locked.user_a_id:
                locked.user_a_unread_count = 0
                locked.user_a_last_read_message_id = latest_message_id
                update_fields = ['user_a_unread_count', 'user_a_last_read_message', 'updated_at']
            else:
                locked.user_b_unread_count = 0
                locked.user_b_last_read_message_id = latest_message_id
                update_fields = ['user_b_unread_count', 'user_b_last_read_message', 'updated_at']
            locked.save(update_fields=update_fields)

        total_unread = total_unread_count_for_profile(profile)
        payload = {
            'type': 'conversation.read',
            'conversationId': locked.id,
            'unreadCount': 0,
            'totalUnreadCount': total_unread,
        }
        publish_chat_event([profile.user_id], payload)
        return Response(payload)


def total_unread_count_for_profile(profile):
    total = ChatConversation.objects.filter(Q(user_a=profile) | Q(user_b=profile)).aggregate(
        total=Sum(
            Case(
                When(user_a=profile, then=F('user_a_unread_count')),
                When(user_b=profile, then=F('user_b_unread_count')),
                default=0,
                output_field=IntegerField(),
            )
        )
    )['total']
    return total or 0


class ChatUnreadCountView(generics.GenericAPIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        profile = get_object_or_404(UserProfile, user=request.user)
        return Response({'totalUnreadCount': total_unread_count_for_profile(profile)})


class CompatibilityViewSet(viewsets.ViewSet):
    permission_classes = [IsAuthenticated]

    @action(detail=False, methods=['post'])
    def check(self, request):
        req_ser = CompatibilityRequestSerializer(data=request.data)
        req_ser.is_valid(raise_exception=True)
        data = req_ser.validated_data

        try:
            user_profile = get_object_or_404(UserProfile, user=request.user)

            # ── Credit check ──
            plan, _ = UserPlan.objects.get_or_create(user=request.user)
            if plan.total_credits == 0:
                return Response({
                    'error': 'No credits remaining. Please purchase credits to continue.',
                    'credits_remaining': 0,
                    'purchase_url': '/api/plan/purchase/',
                }, status=status.HTTP_402_PAYMENT_REQUIRED)

            # ── Resolve target ──
            if data.get('matched_user_id'):
                target = get_object_or_404(UserProfile, id=data['matched_user_id'])
                filter_kwargs = {'user': user_profile, 'matched_user': target, 'matched_private_person': None}
            else:
                target = get_object_or_404(PrivatePerson, id=data['matched_private_person_id'], owner=request.user)
                filter_kwargs = {'user': user_profile, 'matched_user': None, 'matched_private_person': target}

            # ── Call astrology API ──
            compat_data = AstrologyService.get_compatibility(
                user_profile, target,
            )
            if compat_data is None:
                raise Exception(f"Could not perform compatibility. Please try later.")

            with db_transaction.atomic():
                # ── Consume one credit (paid first, then free) ──
                credit_type = plan.consume_credit()
                is_paid_session = (credit_type == 'paid')

                # ── Persist latest result ──
                defaults = {
                    'is_paid':             is_paid_session,
                    'overall_score':       compat_data.get('overall_score'),
                    'compatibility':       compat_data.get('compatibility'),
                    'durability':          compat_data.get('durability'),
                    'chemistry':           compat_data.get('chemistry'),
                    'sizzle':              compat_data.get('sizzle'),
                    'destiny':             compat_data.get('destiny'),
                    'friendship':          compat_data.get('friendship'),
                    'waity':               compat_data.get('waity'),
                    'obstacles':           compat_data.get('obstacles'),
                    'description':         compat_data.get('description', ''),
                    'api_response':        compat_data.get('api_response'),
                }
                obj, _ = CompatibilityScore.objects.update_or_create(**filter_kwargs, defaults=defaults)

                # ── Append successful compatibility API transaction ──
                CompatibilityTransaction.objects.create(
                    **filter_kwargs,
                    compatibility_score=obj,
                    credit_type=credit_type,
                    is_paid=is_paid_session,
                    overall_score=compat_data['overall_score'],
                    credits_remaining_after=plan.total_credits,
                    description=compat_data.get('description', ''),
                    api_response=compat_data.get('api_response'),
                )

            # ── Serialize with plan context ──
            serializer = CompatibilityScoreSerializer(obj, context={'request': request})
            return Response(serializer.data)

        except Exception as e:
            logger.error(f"Compatibility check error: {e}")
            return Response({'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=False, methods=['get'])
    def history(self, request):
        profile = get_object_or_404(UserProfile, user=request.user)
        qs = CompatibilityScore.objects.filter(user=profile).order_by('-created_at')
        return Response(CompatibilityScoreSerializer(qs, many=True, context={'request': request}).data)

    @action(detail=False, methods=['get'])
    def transactions(self, request):
        profile = get_object_or_404(UserProfile, user=request.user)
        qs = (
            CompatibilityTransaction.objects
            .filter(user=profile)
            .select_related(
                'matched_user__user',
                'matched_private_person',
                'compatibility_score',
            )
            .order_by('-created_at')
        )
        return Response(
            CompatibilityTransactionSerializer(qs, many=True, context={'request': request}).data
        )

    @action(detail=False, methods=['get'])
    def top_matches(self, request):
        limit   = int(request.query_params.get('limit', 10))
        profile = get_object_or_404(UserProfile, user=request.user)
        qs      = CompatibilityScore.objects.filter(user=profile).order_by('-overall_score')[:limit]
        return Response(CompatibilityScoreSerializer(qs, many=True, context={'request': request}).data)
    

class SearieConversationViewSet(viewsets.ModelViewSet):
    """Persistent, authenticated conversations with the server-side SEARIE agent."""

    permission_classes = [IsAuthenticated]
    throttle_classes = [SearieRateThrottle]
    serializer_class = SearieConversationSerializer

    def get_queryset(self):
        profile = get_object_or_404(UserProfile, user=self.request.user)
        return SearieConversation.objects.filter(owner=profile).select_related('compatibility_score')

    def create(self, request):
        request_serializer = SearieConversationCreateSerializer(data=request.data)
        request_serializer.is_valid(raise_exception=True)
        data = request_serializer.validated_data
        profile = get_object_or_404(UserProfile, user=request.user)
        compatibility_score = get_object_or_404(
            CompatibilityScore.objects.select_related('user__user', 'matched_user__user', 'matched_private_person'),
            id=data['compatibility_score_id'], user=profile,
        )
        try:
            payload = build_searie_payload(
                compatibility_score,
                relationship_context=data['relationship_context'],
                relationship_notes=data.get('relationship_notes', ''),
            )
            conversation = SearieConversation.objects.create(
                owner=profile, compatibility_score=compatibility_score,
                relationship_context=data['relationship_context'],
                relationship_notes=data.get('relationship_notes', ''), payload_snapshot=payload,
            )
            opener = SearieMessage.objects.create(
                conversation=conversation, role='user', content=DEFAULT_OPENER, is_internal=True,
            )
            provider_response = searie_reply(
                couple=payload,
                history=[{'role': opener.role, 'content': opener.content}],
                initial=True,
            )
            assistant_message = SearieMessage.objects.create(
                conversation=conversation, role='assistant', content=provider_response.text,
            )
            store_searie_usage(assistant_message, provider_response)
        except (SearieProviderError, ImproperlyConfigured) as exc:
            if 'conversation' in locals():
                conversation.delete()
            return Response({'detail': str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        except ValidationError as exc:
            return Response({'detail': exc.messages}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            SearieConversationSerializer(conversation, context={'request': request}).data,
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=['post'])
    def messages(self, request, pk=None):
        conversation = self.get_object()
        request_serializer = SearieMessageCreateSerializer(data=request.data)
        request_serializer.is_valid(raise_exception=True)
        user_message = SearieMessage.objects.create(
            conversation=conversation, role='user', content=request_serializer.validated_data['content'],
        )
        try:
            summary, history = searie_context_for_reply(conversation)
            provider_response = searie_reply(
                couple=conversation.payload_snapshot, history=history, summary=summary,
            )
        except (SearieProviderError, ImproperlyConfigured) as exc:
            user_message.delete()
            return Response({'detail': str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        assistant_message = SearieMessage.objects.create(
            conversation=conversation, role='assistant', content=provider_response.text,
        )
        store_searie_usage(assistant_message, provider_response)
        conversation.save(update_fields=['updated_at'])
        return Response(SearieMessageSerializer(assistant_message).data, status=status.HTTP_201_CREATED)


class PlanViewSet(viewsets.ViewSet):
    permission_classes = [IsAuthenticated]

    @action(detail=False, methods=['get'])
    def me(self, request):
        """Get current user's credit balance."""
        plan, _ = UserPlan.objects.get_or_create(user=request.user)
        config   = FeatureFlag.get()
        return Response({
            'free_credits':         plan.free_credits,
            'paid_credits':         plan.paid_credits,
            'total_credits':        plan.total_credits,
            'paid_credit_price_usd': str(config.paid_credit_price_usd),
            'credits_per_purchase': config.credits_per_purchase,
        })

    @action(detail=False, methods=['post'])
    def purchase(self, request):
        config = FeatureFlag.get()

        if request.data.get('payment_reference'):
            serializer = PurchaseCreditsSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            plan, _ = UserPlan.objects.get_or_create(user=request.user)

            payment = PaymentRecord.objects.create(
                user=request.user,
                amount_usd=config.paid_credit_price_usd * config.credits_per_purchase,
                credits_purchased=config.credits_per_purchase,
                status='completed',
                payment_reference=serializer.validated_data['payment_reference'],
                completed_at=timezone.now(),
            )

            plan.add_paid_credits(config.credits_per_purchase)

            return Response({
                'detail': f'{config.credits_per_purchase} paid credits added to your account.',
                'credits_purchased': config.credits_per_purchase,
                'paid_credits': plan.paid_credits,
                'total_credits': plan.total_credits,
                'payment_id': payment.id,
                'credits': plan.total_credits,
            }, status=status.HTTP_201_CREATED)

        try:
            stripe = get_stripe_client()
        except ImproperlyConfigured as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        success_url, cancel_url = get_checkout_urls()
        amount_usd = config.paid_credit_price_usd * config.credits_per_purchase
        amount_cents = int(amount_usd * 100)

        checkout_session = stripe.checkout.Session.create(
            mode='payment',
            success_url=success_url,
            cancel_url=cancel_url,
            payment_method_types=['card'],
            customer_email=request.user.email or None,
            metadata={
                'user_id': str(request.user.id),
                'credits_purchased': str(config.credits_per_purchase),
            },
            line_items=[
                {
                    'quantity': 1,
                    'price_data': {
                        'currency': 'usd',
                        'unit_amount': amount_cents,
                        'product_data': {
                            'name': f'{config.credits_per_purchase} Matchmaking Credits',
                            'description': 'Unlock premium compatibility insights and additional checks.',
                        },
                    },
                }
            ],
        )

        PaymentRecord.objects.create(
            user=request.user,
            amount_usd=amount_usd,
            credits_purchased=config.credits_per_purchase,
            status='pending',
            payment_reference=checkout_session.id,
        )

        return Response({
            'checkout_url': checkout_session.url,
            'session_id': checkout_session.id,
            'credits_purchased': config.credits_per_purchase,
            'amount_usd': str(amount_usd),
        }, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=['post'])
    def purchase_confirm(self, request):
        serializer = CheckoutSessionConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        session_id = serializer.validated_data['session_id']

        payment = PaymentRecord.objects.filter(
            payment_reference=session_id,
        ).select_related('user').first()
        if payment and payment.user_id != request.user.id:
            return Response(
                {'detail': 'This Stripe session does not belong to the current user.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        try:
            stripe = get_stripe_client()
        except ImproperlyConfigured as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        try:
            checkout_session = stripe.checkout.Session.retrieve(session_id)
        except Exception:
            return Response(
                {'detail': 'Unable to retrieve the Stripe checkout session.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        metadata = checkout_session.get('metadata') or {}
        metadata_user_id = metadata.get('user_id')
        if metadata_user_id and str(request.user.id) != str(metadata_user_id):
            return Response(
                {'detail': 'This Stripe session does not belong to the current user.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        try:
            payment, _ = finalize_checkout_session(checkout_session)
        except ValueError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        plan, _ = UserPlan.objects.get_or_create(user=request.user)

        return Response({
            'detail': f'{payment.credits_purchased} paid credits added to your account.',
            'credits_purchased': payment.credits_purchased,
            'paid_credits': plan.paid_credits,
            'total_credits': plan.total_credits,
            'payment_id': payment.id,
            'credits': plan.total_credits,
        })

    @action(detail=False, methods=['get'])
    def payment_history(self, request):
        """List all payments made by current user."""
        payments = PaymentRecord.objects.filter(user=request.user)
        return Response(PaymentRecordSerializer(payments, many=True).data)

    @action(detail=False, methods=['get'])
    def parameters(self, request):
        """
        List all compatibility parameters with free/paid status.
        Useful for the frontend to show what's locked vs unlocked.
        """
        params = CompatibilityParameter.objects.filter(is_active=True)
        return Response(CompatibilityParameterSerializer(params, many=True).data)


@csrf_exempt
def stripe_webhook(request):
    if request.method != 'POST':
        return JsonResponse({'detail': 'Method not allowed.'}, status=405)

    webhook_secret = getattr(settings, 'STRIPE_WEBHOOK_SECRET', '')
    if not webhook_secret:
        return JsonResponse({'detail': 'Stripe webhook is not configured.'}, status=503)

    try:
        stripe = get_stripe_client()
        event = stripe.Webhook.construct_event(
            payload=request.body,
            sig_header=request.META.get('HTTP_STRIPE_SIGNATURE', ''),
            secret=webhook_secret,
        )
    except ImproperlyConfigured as exc:
        logger.exception("Stripe webhook configuration error: %s", exc)
        return JsonResponse({'detail': str(exc)}, status=503)
    except Exception as exc:
        logger.warning("Stripe webhook rejected: %s", exc)
        return JsonResponse({'detail': 'Invalid Stripe webhook payload.'}, status=400)

    event_type = event.get('type')
    session = event.get('data', {}).get('object', {})

    try:
        if event_type == 'checkout.session.completed':
            finalize_checkout_session(session)
        elif event_type == 'checkout.session.expired':
            mark_payment_record_failed(session.get('id'))
    except Exception as exc:
        logger.exception("Failed to process Stripe webhook %s: %s", event_type, exc)
        return JsonResponse({'detail': 'Unable to process Stripe webhook.'}, status=400)

    return HttpResponse(status=200)
