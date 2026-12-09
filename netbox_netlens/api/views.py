from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from netbox.api.authentication import IsAuthenticatedOrLoginNotRequired

from netbox_netlens.graph.build import build_graph


class GraphView(APIView):
    permission_classes = [IsAuthenticatedOrLoginNotRequired]

    def get(self, request):
        if not request.user.has_perm('netbox_netlens.view_topology'):
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied
        try:
            result = build_graph(request.user, request.GET)
        except DjangoValidationError as exc:
            from rest_framework.exceptions import ValidationError as DRFValidationError
            raise DRFValidationError(detail=exc.messages)
        return Response(result)