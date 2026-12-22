from rest_framework import generics, permissions, serializers
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle, UserRateThrottle
from rest_framework.views import APIView

from audit.models import record
from core.files import private_file_response
from core.throttles import WriteScopedThrottle
from billing import manual
from billing.models import ManualPayment, ManualPaymentMethod, Subscription


class MethodSerializer(serializers.ModelSerializer):
    class Meta:
        model = ManualPaymentMethod
        fields = ["id", "title", "instructions"]


class ManualPaymentSerializer(serializers.ModelSerializer):
    project_name = serializers.CharField(source="subscription.project.name", read_only=True)
    method_title = serializers.CharField(source="method.title", read_only=True)

    class Meta:
        model = ManualPayment
        fields = ["id", "project_name", "method_title", "months", "amount_cents", "reference", "status", "reviewer_note", "created_at", "reviewed_at"]
        read_only_fields = fields


def _own_subscription(user, subscription_id):
    return generics.get_object_or_404(Subscription.objects.for_user(user).select_related("plan", "project"), id=subscription_id)


class ManualMethodListView(generics.ListAPIView):
    """GET /billing/manual/methods/ -- empty when the operator has not set up bank transfer."""

    permission_classes = [permissions.IsAuthenticated]
    serializer_class = MethodSerializer
    pagination_class = None

    def get_queryset(self):
        return ManualPaymentMethod.objects.filter(is_active=True)


class ManualQuoteView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, subscription_id):
        sub = _own_subscription(request.user, subscription_id)
        try:
            cents = manual.quote_cents(sub, int(request.query_params.get("months", 1)))
        except (ValueError, manual.ManualPaymentError) as exc:
            return Response({"error": {"code": "bad_months", "message": str(exc)}}, status=400)
        return Response({"amount_cents": cents, "months": int(request.query_params.get("months", 1))})


class ManualPaymentListCreateView(APIView):
    """GET lists my payments; POST (multipart: method, months, reference, receipt) submits one for review."""

    permission_classes = [permissions.IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]
    throttle_classes = [AnonRateThrottle, UserRateThrottle, WriteScopedThrottle]
    write_throttle_scope = "payment_submit"

    def get(self, request):
        qs = ManualPayment.objects.filter(subscription__in=Subscription.objects.for_user(request.user)).select_related("subscription__project", "method")
        return Response(ManualPaymentSerializer(qs, many=True).data)

    def post(self, request, subscription_id=None):
        sub = _own_subscription(request.user, subscription_id or request.data.get("subscription"))
        if not manual.can_pay_manually(sub):
            return Response({"error": {"code": "not_available", "message": "This project is billed by card. Cancel the card subscription first, or contact support."}}, status=409)
        method = ManualPaymentMethod.objects.filter(is_active=True, pk=request.data.get("method")).first()
        receipt = request.FILES.get("receipt")
        if not method or not receipt:
            return Response({"error": {"code": "missing_fields", "message": "Choose a bank method and attach the receipt."}}, status=400)
        try:
            months = int(request.data.get("months", 1))
            manual.check_receipt(receipt)
            cents = manual.quote_cents(sub, months)
        except (ValueError, manual.ManualPaymentError) as exc:
            return Response({"error": {"code": "invalid", "message": str(exc)}}, status=400)
        if sub.manual_payments.filter(status="pending").exists():
            return Response({"error": {"code": "already_pending", "message": "You already have a transfer waiting for review for this project."}}, status=409)
        payment = ManualPayment.objects.create(
            subscription=sub, method=method, submitted_by=request.user, months=months, amount_cents=cents,
            reference=str(request.data.get("reference", ""))[:120], receipt=receipt,
        )
        record("manual_payment.submitted", payment, actor=request.user, amount_cents=cents)
        from branding.alerts import alert_operator

        alert_operator("Bank transfer waiting for approval", f"{request.user.email} says they paid ${cents / 100:,.2f} for {sub.project.name}. Review it in Admin, Manual payments.")
        return Response(ManualPaymentSerializer(payment).data, status=201)


class ManualPaymentCancelView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, payment_id):
        payment = generics.get_object_or_404(ManualPayment.objects.filter(subscription__in=Subscription.objects.for_user(request.user)), pk=payment_id)
        if payment.status != "pending":
            return Response({"error": {"code": "not_pending", "message": f"This payment is already {payment.status}."}}, status=409)
        payment.status = "cancelled"
        payment.save(update_fields=["status"])
        return Response(ManualPaymentSerializer(payment).data)


class ManualReceiptView(APIView):
    """GET /billing/manual/<id>/receipt/ -- the owner of the payment, or staff. Never a public URL."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, payment_id):
        qs = ManualPayment.objects.all() if request.user.is_staff else ManualPayment.objects.filter(subscription__in=Subscription.objects.for_user(request.user))
        payment = generics.get_object_or_404(qs, pk=payment_id)
        return private_file_response(payment.receipt, "receipt")
