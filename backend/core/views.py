from django.shortcuts import render

# Create your views here.
def home(request):
    context = {
        "platform_name": "VUA serviceDesk",
        "headline":"Report and track maintainance requests",
        "active_requests": 0,
    }
    return render(request, "core/home.html", context)
def about(request):
    project_roles = [
        "Requester",
        "Coordinator",
        "Technician",
        "Administrator",
    ]
    return render(
        request,
        "core/about.html",
        {"project_roles": project_roles},
    )
def contact(request):
    context = {
        "department_name": "ICT Support Department",
        "email": "support@vuaservicedesk.com",
        "office_hours": "Monday - Friday, 9:00 AM - 4:00 PM",
    }
    return render(request, "core/contact.html", context)


def workflow(request):
    stages = [
        "Request submitted",
        "Request triaged",
        "Technician assigned",
        "Request resolved",
    ]
    return render(request, "core/workflow.html", {"stages": stages})