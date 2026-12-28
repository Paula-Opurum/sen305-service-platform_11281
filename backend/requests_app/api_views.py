from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from .models import Category, ServiceRequest
from .permissions import IsRequestOwnerOrStaff
from .selectors import service_request_filter, service_request_get
from .serializers import (
    CommentCreateSerializer,
    CommentSerializer,
    ServiceRequestReadSerializer,
    ServiceRequestWriteSerializer,
    CategorySerializer,
)
from .services import (
    comment_create,
    internal_comment_create,
    service_request_create,
    service_request_update,
)
from .serializers import AssignmentSerializer, ResolutionSerializer
from .services import service_request_assign, service_request_resolve
from django.db.models import Count, Q
from drf_spectacular.utils import extend_schema, OpenApiResponse
class CategoryViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Category.objects.filter(is_active=True).order_by("name")
    serializer_class = CategorySerializer
    permission_classes = [IsAuthenticated]
class ServiceRequestViewSet(viewsets.ModelViewSet):
    permission_classes = [IsAuthenticated, IsRequestOwnerOrStaff]
    filterset_fields = ["status", "priority", "category"]
    search_fields = ["title", "description", "location"]
    ordering_fields = ["created_at", "updated_at", "priority"]
    ordering = ["-created_at"]
    http_method_names = ["get", "post", "patch", "head", "options"]
    def get_queryset(self):
        return service_request_filter(user=self.request.user)
    @extend_schema(
        summary="Get request summary",
        description="Returns counts of service requests by status. Results are scoped to the authenticated user's permissions.",
        responses={
            200: OpenApiResponse(description="Request counts returned successfully."),
            401: OpenApiResponse(description="Authentication required or invalid credentials."),
        },
    )
    @action(detail=False, methods=["get"], url_path="summary")
    def summary(self, request):
        queryset = self.get_queryset()

        summary = queryset.aggregate(
            total=Count("id"),
            open=Count("id", filter=Q(status="open")),
            assigned=Count("id", filter=Q(status="assigned")),
            in_progress=Count("id", filter=Q(status="in_progress")),
            resolved=Count("id", filter=Q(status="resolved")),
            closed=Count("id", filter=Q(status="closed")),
        )

        return Response(summary)
    def get_serializer_class(self):
        if self.action in {"create", "partial_update"}:
            return ServiceRequestWriteSerializer
        return ServiceRequestReadSerializer
    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        item = service_request_create(
            requester=request.user,
            **serializer.validated_data,
        )
        output = ServiceRequestReadSerializer(item, context={"request": request})
        return Response(output.data, status=status.HTTP_201_CREATED)
    def partial_update(self, request, *args, **kwargs):
        item = self.get_object()
        serializer = self.get_serializer(item, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        values = {
            "category": serializer.validated_data.get("category", item.category),
            "title": serializer.validated_data.get("title", item.title),
            "description": serializer.validated_data.get("description", item.description),
            "location": serializer.validated_data.get("location", item.location),
            "priority": serializer.validated_data.get("priority", item.priority),
        }
        try:
            item = service_request_update(item=item, actor=request.user, **values)
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages}, status=status.HTTP_400_BAD_REQUEST)
        output = ServiceRequestReadSerializer(item, context={"request": request})
        return Response(output.data)
    @extend_schema(
        summary="Add a public comment",
        description="Adds a public comment to a service request. The authenticated user is automatically set as the author.",
        request=CommentCreateSerializer,
        responses={
            201: CommentSerializer,
            400: OpenApiResponse(description="Invalid comment body."),
            401: OpenApiResponse(description="Authentication required."),
            404: OpenApiResponse(description="Service request not found or inaccessible."),
        },
    )
    @action(detail=True, methods=["post"], url_path="comments")
    def add_comment(self, request, pk=None):
        item = self.get_object()
        serializer = CommentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        comment = comment_create(
            item=item,
            author=request.user,
            **serializer.validated_data,
        )
        output = CommentSerializer(comment, context={"request": request})
        return Response(output.data, status=status.HTTP_201_CREATED)

    @extend_schema(
        summary="Assign a service request",
        description="Assigns a service request to an active staff technician. Staff access is required.",
        request=AssignmentSerializer,
        responses={
            200: ServiceRequestReadSerializer,
            400: OpenApiResponse(description="Invalid assignment or request state."),
            401: OpenApiResponse(description="Authentication required."),
            403: OpenApiResponse(description="Staff access required."),
            404: OpenApiResponse(description="Service request not found."),
        },
    )
    @action(detail=True, methods=["post"], url_path="assign")
    def assign(self, request, pk=None):
        if not request.user.is_staff:
            raise PermissionDenied("Staff access is required.")
        item = self.get_object()
        serializer = AssignmentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            service_request_assign(
                item=item,
                technician=serializer.validated_data["technician"],
                actor=request.user,
            )
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages}, status=status.HTTP_400_BAD_REQUEST)
        item.refresh_from_db()
        return Response(ServiceRequestReadSerializer(item).data)
    @extend_schema(
        summary="Add an internal staff comment",
        description="Adds a private comment visible only to staff members. Staff access is required.",
        request=CommentCreateSerializer,
        responses={
            201: CommentSerializer,
            400: OpenApiResponse(description="Invalid comment body."),
            401: OpenApiResponse(description="Authentication required."),
            403: OpenApiResponse(description="Staff access required."),
            404: OpenApiResponse(description="Service request not found."),
        },
    )
    @action(detail=True, methods=["post"], url_path="internal-comments")
    def add_internal_comment(self, request, pk=None):
        if not request.user.is_staff:
            raise PermissionDenied("Staff access is required.")

        item = self.get_object()
        serializer = CommentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        comment = internal_comment_create(
            item=item,
            author=request.user,
            **serializer.validated_data,
        )

        output = CommentSerializer(comment, context={"request": request})
        return Response(output.data, status=status.HTTP_201_CREATED)
    @extend_schema(
        summary="Resolve a service request",
        description="Records the work notes and resolves a service request.",
        request=ResolutionSerializer,
        responses={
            200: ServiceRequestReadSerializer,
            400: OpenApiResponse(description="Invalid resolution details or request state."),
            401: OpenApiResponse(description="Authentication required."),
            403: OpenApiResponse(description="Permission denied."),
            404: OpenApiResponse(description="Service request not found."),
        },
    )
    @action(detail=True, methods=["post"], url_path="resolve")
    def resolve(self, request, pk=None):
        item = self.get_object()
        serializer = ResolutionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            item = service_request_resolve(
                item=item,
                actor=request.user,
                **serializer.validated_data,
            )
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages}, status=status.HTTP_400_BAD_REQUEST)
        return Response(ServiceRequestReadSerializer(item).data)
