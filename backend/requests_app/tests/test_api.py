from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase
from requests_app.models import Category, Comment, ServiceRequest
class ServiceRequestApiTests(APITestCase):
    def setUp(self):
        User = get_user_model()
        self.owner = User.objects.create_user("owner", password="pass12345")
        self.other = User.objects.create_user("other", password="pass12345")
        self.staff = User.objects.create_user(
            "staff", password="pass12345", is_staff=True
        )
        self.category = Category.objects.create(name="ICT Support", is_active=True)
        self.item = ServiceRequest.objects.create(
            requester=self.owner,
            category=self.category,
            title="Laboratory computer cannot start",
            description="The workstation has no power indication.",
            location="Software Laboratory",
            priority=3,
        )
        self.list_url = reverse("service-request-list")
        self.detail_url = reverse("service-request-detail", args=[self.item.id])
    def test_anonymous_user_cannot_list_requests(self):
        response = self.client.get(self.list_url)
        self.assertIn(response.status_code, {
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        })
    def test_owner_can_retrieve_request(self):
        self.client.force_authenticate(self.owner)
        response = self.client.get(self.detail_url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["id"], str(self.item.id))
    def test_other_requester_receives_not_found(self):
        self.client.force_authenticate(self.other)
        response = self.client.get(self.detail_url)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
    def test_create_ignores_server_owned_fields(self):
        self.client.force_authenticate(self.owner)
        response = self.client.post(self.list_url, {
            "category": self.category.id,
            "title": "Projector loses signal repeatedly",
            "description": "HDMI signal disappears after ten minutes.",
            "location": "Room B12",
            "priority": 3,
            "requester": self.other.id,
            "status": "RESOLVED",
        }, format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        created = ServiceRequest.objects.get(id=response.data["id"])
        self.assertEqual(created.requester, self.owner)
        self.assertEqual(created.status, ServiceRequest.Status.OPEN)

    def test_owner_can_add_comment(self):
        self.client.force_authenticate(self.owner)
        url = reverse("service-request-add-comment", args=[self.item.id])
        response = self.client.post(url, {"body": "Cable checked."}, format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        comment = Comment.objects.get(service_request=self.item)
        self.assertEqual(comment.author, self.owner)
    def test_staff_can_add_internal_comment(self):
        self.client.force_authenticate(self.staff)
        url = reverse("service-request-add-internal-comment", args=[self.item.id])
        response = self.client.post(
            url,
            {"body": "Staff-only investigation note."},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        comment = Comment.objects.get(service_request=self.item)
        self.assertEqual(comment.author, self.staff)
        self.assertTrue(comment.is_internal)
    def test_requester_cannot_add_internal_comment(self):
        self.client.force_authenticate(self.owner)
        url = reverse("service-request-add-internal-comment", args=[self.item.id])
        response = self.client.post(
            url,
            {"body": "This should be denied."},
            format="json",
        )

    
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
    def test_internal_comments_are_hidden_from_requesters(self):
        Comment.objects.create(
            service_request=self.item,
            author=self.staff,
            body="Staff-only note.",
            is_internal=True,
        )
        Comment.objects.create(
            service_request=self.item,
            author=self.owner,
            body="Public comment.",
            is_internal=False,
        )

        self.client.force_authenticate(self.owner)
        requester_response = self.client.get(self.detail_url)

        self.assertEqual(requester_response.status_code, status.HTTP_200_OK)
        requester_comments = requester_response.data["comments"]
        self.assertEqual(len(requester_comments), 1)
        self.assertEqual(requester_comments[0]["body"], "Public comment.")

        self.client.force_authenticate(self.staff)
        staff_response = self.client.get(self.detail_url)

        self.assertEqual(staff_response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(staff_response.data["comments"]), 2)
    def test_list_contains_only_current_user_items(self):
        ServiceRequest.objects.create(
            requester=self.other, category=self.category,
            title="Other user request record",
            description="This record must not appear for the owner.",
            location="Room C10", priority=1,
        )
        self.client.force_authenticate(self.owner)
        response = self.client.get(self.list_url)
        returned_ids = {row["id"] for row in response.data["results"]}
        self.assertIn(str(self.item.id), returned_ids)
        self.assertEqual(len(returned_ids), 1)
    def test_status_filter(self):
        self.client.force_authenticate(self.owner)
        response = self.client.get(self.list_url, {"status": "open"})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(all(row["status"] == "open" for row in response.data["results"]))
    def test_requester_summary_counts_only_own_requests(self):
        ServiceRequest.objects.create(
            requester=self.other,
            category=self.category,
            title="Other user's request",
            description="This belongs to another requester.",
            location="Room C10",
            priority=2,
            status=ServiceRequest.Status.RESOLVED,
        )

        self.client.force_authenticate(self.owner)
        url = reverse("service-request-summary")
        response = self.client.get(url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["total"], 1)
        self.assertEqual(response.data["open"], 1)
        self.assertEqual(response.data["resolved"], 0)

    def test_staff_summary_counts_all_requests(self):
        ServiceRequest.objects.create(
            requester=self.other,
            category=self.category,
            title="Other user's request",
            description="This belongs to another requester.",
            location="Room C10",
            priority=2,
            status=ServiceRequest.Status.RESOLVED,
        )

        self.client.force_authenticate(self.staff)
        url = reverse("service-request-summary")
        response = self.client.get(url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["total"], 2)
        self.assertEqual(response.data["open"], 1)
        self.assertEqual(response.data["resolved"], 1)
class CategoryApiTests(APITestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user("category_user", password="pass12345")
        self.active = Category.objects.create(name="Active Category", is_active=True)
        self.inactive = Category.objects.create(name="Inactive Category", is_active=False)
        self.list_url = reverse("category-list")

    def test_authenticated_user_can_list_active_categories(self):
        self.client.force_authenticate(self.user)
        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        names = [item["name"] for item in response.data["results"]]
        self.assertIn("Active Category", names)
        self.assertNotIn("Inactive Category", names)
        self.assertEqual(names, sorted(names))

    def test_category_post_is_not_allowed(self):
        self.client.force_authenticate(self.user)
        response = self.client.post(
            self.list_url,
            {"name": "New Category"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)
