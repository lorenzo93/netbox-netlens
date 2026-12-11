from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from netbox_netlens.graph import OPTION_PARAMS
from netbox_netlens.graph.build import build_graph


def _forbidden():
    from rest_framework.exceptions import PermissionDenied
    raise PermissionDenied


def _check_perm(request):
    if not request.user.has_perm('netbox_netlens.view_topology'):
        _forbidden()


class GraphView(APIView):
    # NetBox's default TokenPermissions would require add/change/delete perms
    # on SavedLayout for unsafe methods; the view checks view_topology itself.
    permission_classes = []

    def get(self, request):
        _check_perm(request)
        try:
            result = build_graph(request.user, request.GET)
        except DjangoValidationError as exc:
            from rest_framework.exceptions import ValidationError as DRFValidationError
            raise DRFValidationError(detail=exc.messages)
        return Response(result)


class LayoutView(APIView):
    """GET → {"positions": {...}}; PUT merges; DELETE clears (§10)."""
    permission_classes = []
    view = None

    def _layout(self, request):
        from netbox_netlens.models import SavedLayout
        layout, _created = SavedLayout.objects.get_or_create(
            user=request.user, view=self.view)
        return layout

    def get(self, request, view):
        _check_perm(request)
        if view not in ('physical', 'logical'):
            from rest_framework.exceptions import ValidationError as DRFValidationError
            raise DRFValidationError({'view': ['Must be physical or logical.']})
        self.view = view
        layout = self._layout(request)
        return Response({'positions': layout.positions})

    def put(self, request, view):
        _check_perm(request)
        if view not in ('physical', 'logical'):
            from rest_framework.exceptions import ValidationError as DRFValidationError
            raise DRFValidationError({'view': ['Must be physical or logical.']})
        self.view = view
        positions = request.data.get('positions') if isinstance(request.data, dict) else None
        if not isinstance(positions, dict):
            from rest_framework.exceptions import ValidationError as DRFValidationError
            raise DRFValidationError({'positions': ['Must be an object.']})
        if len(positions) > 5000:
            from rest_framework.exceptions import ValidationError as DRFValidationError
            raise DRFValidationError({'positions': ['At most 5000 entries.']})
        for key, value in positions.items():
            if not isinstance(key, str) or not isinstance(value, list) or len(value) != 2 \
                    or not all(isinstance(v, (int, float)) for v in value):
                from rest_framework.exceptions import ValidationError as DRFValidationError
                raise DRFValidationError({'positions': ['Values must be [number, number].']})
        layout = self._layout(request)
        merged = dict(layout.positions or {})
        merged.update(positions)
        layout.positions = merged
        layout.save()
        return Response({'positions': layout.positions})

    def delete(self, request, view):
        _check_perm(request)
        from netbox_netlens.models import SavedLayout
        SavedLayout.objects.filter(user=request.user, view=view).delete()
        return Response(status=204)


class PreferencesView(APIView):
    """GET/PUT the user's NetLens options (§10)."""
    permission_classes = []

    def get(self, request):
        _check_perm(request)
        cfg = getattr(request.user, 'config', None)
        options = {}
        save_positions = False
        if cfg is not None:
            try:
                options = cfg.get('plugins.netlens.options', {}) or {}
            except Exception:
                options = {}
            try:
                save_positions = bool(cfg.get('plugins.netlens.save_positions'))
            except Exception:
                save_positions = False
        return Response({'options': options, 'save_positions': save_positions})

    def put(self, request):
        _check_perm(request)
        cfg = getattr(request.user, 'config', None)
        if cfg is None:
            _forbidden()
        data = request.data if isinstance(request.data, dict) else {}
        options = data.get('options')
        if isinstance(options, dict):
            clean = {k: v for k, v in options.items() if k in OPTION_PARAMS}
            cfg.set('plugins.netlens.options', clean, commit=True)
        if 'save_positions' in data:
            cfg.set('plugins.netlens.save_positions', bool(data.get('save_positions')),
                    commit=True)
        return self.get(request)
