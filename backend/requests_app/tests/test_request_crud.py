from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from requests_app.models import Category, ServiceRequest
from django.core.exceptions import ValidationError
from django.utils import timezone
from requests_app.models import WorkOrder
from requests_app.services import service_request_resolve
class ServiceRequestCrudTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.owner = User.objects.create_user("owner", password="pass12345")
        self.other = User.objects.create_user("other", password="pass12345")
        self.category = Category.objects.create(name="Facilities")
        self.item = ServiceRequest.objects.create(
            requester=self.owner, category=self.category,
            title="Projector does not display",
            description="The projector reports no HDMI signal.",
            location="Room B12", priority=3,
        )
    def test_list_requires_login(self):
        response = self.client.get(reverse("requests:list"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)
    def test_owner_can_open_detail(self):
        self.client.force_login(self.owner)
        response = self.client.get(reverse("requests:detail", args=[self.item.id]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.item.title)
    def test_other_requester_receives_404(self):
        self.client.force_login(self.other)
        response = self.client.get(reverse("requests:detail", args=[self.item.id]))
        self.assertEqual(response.status_code, 404)
    def test_valid_post_creates_request_for_logged_in_user(self):
        self.client.force_login(self.owner)
        response = self.client.post(reverse("requests:create"), {
            "category": self.category.id,
            "title": "Air conditioner leaks water",
            "description": "Water drips near the laboratory entrance.",
            "location": "Software Laboratory", "priority": "3",
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(ServiceRequest.objects.filter(
            requester=self.owner, title="Air conditioner leaks water"
        ).exists())
    def test_invalid_post_does_not_create_request(self):
        self.client.force_login(self.owner)
        before = ServiceRequest.objects.count()
        response = self.client.post(reverse("requests:create"), {
            "category": self.category.id, "title": "Short",
            "description": "", "location": "", "priority": "HIGH",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(ServiceRequest.objects.count(), before)
        self.assertContains(response, "Use at least 8 characters.")


class PartMTests(TestCase):
    def setUp(self):
        User = get_user_model()

        self.owner = User.objects.create_user(
            "partm_owner", password="pass12345"
        )
        self.other = User.objects.create_user(
            "partm_other", password="pass12345"
        )
        self.staff = User.objects.create_user(
            "partm_staff", password="pass12345", is_staff=True
        )
        self.technician = User.objects.create_user(
            "partm_technician", password="pass12345", is_staff=True
        )

        self.category = Category.objects.create(name="Part M Facilities")

        self.item = ServiceRequest.objects.create(
            requester=self.owner,
            category=self.category,
            title="Projector repair request",
            description="Projector is not working.",
            location="Room A1",
            priority=3,
        )

    def test_non_staff_assignment_returns_403(self):
        self.client.force_login(self.owner)

        response = self.client.post(
            reverse("requests:assign", args=[self.item.id]),
            {"technician": self.technician.id},
        )

        self.assertEqual(response.status_code, 403)
        self.assertEqual(WorkOrder.objects.count(), 0)

    def test_staff_assignment_creates_work_order(self):
        self.client.force_login(self.staff)

        response = self.client.post(
            reverse("requests:assign", args=[self.item.id]),
            {"technician": self.technician.id},
        )

        self.assertEqual(response.status_code, 302)
        self.item.refresh_from_db()

        self.assertEqual(self.item.status, ServiceRequest.Status.ASSIGNED)
        self.assertEqual(WorkOrder.objects.filter(
            service_request=self.item
        ).count(), 1)

    def test_resolution_without_assignment_is_rejected(self):
        with self.assertRaises(ValidationError):
            service_request_resolve(
                item=self.item,
                actor=self.owner,
                work_notes="Repair completed.",
            )

        self.item.refresh_from_db()
        self.assertEqual(self.item.status, ServiceRequest.Status.OPEN)
        self.assertIsNone(self.item.resolved_at)

    def test_assigned_technician_can_resolve_request(self):
        WorkOrder.objects.create(
            service_request=self.item,
            technician=self.technician,
        )

        self.client.force_login(self.technician)

        response = self.client.post(
            reverse("requests:resolve", args=[self.item.id]),
            {"work_notes": "Projector repaired and tested."},
        )

        self.assertEqual(response.status_code, 302)

        self.item.refresh_from_db()
        work_order = WorkOrder.objects.get(service_request=self.item)

        self.assertEqual(self.item.status, ServiceRequest.Status.RESOLVED)
        self.assertIsNotNone(self.item.resolved_at)
        self.assertEqual(
            self.item.resolution_summary,
            "Projector repaired and tested.",
        )
        self.assertEqual(
            work_order.work_notes,
            "Projector repaired and tested.",
        )
        self.assertIsNotNone(work_order.completed_at)

    def test_filtered_pagination_preserves_filters(self):
        for number in range(12):
            ServiceRequest.objects.create(
                requester=self.owner,
                category=self.category,
                title=f"Printer issue {number}",
                description="Printer needs attention.",
                location="Room A1",
                priority=3,
            )

        self.client.force_login(self.staff)

        response = self.client.get(
            reverse("requests:list"),
            {"q": "Printer", "status": "open", "page": "2"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["page_obj"].number, 2)
        self.assertEqual(response.context["selected_status"], "open")
        self.assertEqual(response.context["query"], "Printer")
        self.assertIn("q=Printer", response.context["query_string"])
        self.assertIn("status=open", response.context["query_string"])

    def test_summary_counts_only_include_visible_requests(self):
        other_request = ServiceRequest.objects.create(
            requester=self.other,
            category=self.category,
            title="Other user's request",
            description="Another request.",
            location="Room B1",
            priority=3,
            status=ServiceRequest.Status.ASSIGNED,
        )

        from requests_app.selectors import service_request_summary_counts

        owner_counts = service_request_summary_counts(user=self.owner)
        staff_counts = service_request_summary_counts(user=self.staff)

        self.assertEqual(owner_counts["open_count"], 1)
        self.assertEqual(owner_counts["assigned_count"], 0)
        self.assertEqual(staff_counts["assigned_count"], 1)
