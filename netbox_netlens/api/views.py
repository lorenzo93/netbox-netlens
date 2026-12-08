from rest_framework.response import Response
from rest_framework.views import APIView

from netbox.api.authentication import IsAuthenticatedOrLoginNotRequired


class GraphView(APIView):
    permission_classes = [IsAuthenticatedOrLoginNotRequired]

    def get(self, request):
        if not request.user.has_perm('netbox_netlens.view_topology'):
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied
        return Response({'empty': True})