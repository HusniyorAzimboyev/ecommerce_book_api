from rest_framework import permissions


class IsStaffOrReadOnly(permissions.BasePermission):
    """
    Anyone (including anonymous visitors) can read; only staff can write.
    Used for the public catalog: books, genres, authors, flash sales.
    """

    def has_permission(self, request, view):
        if request.method in permissions.SAFE_METHODS:
            return True
        return bool(request.user and request.user.is_staff)


class IsOwnerOrReadOnly(permissions.BasePermission):
    """
    Anyone can read; authenticated users can create; only the owner
    (or staff) can change or delete an object. The object needs a `user` field.
    """

    def has_permission(self, request, view):
        if request.method in permissions.SAFE_METHODS:
            return True
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj):
        if request.method in permissions.SAFE_METHODS:
            return True
        return request.user.is_staff or obj.user_id == request.user.id


# Kept for backwards compatibility with existing imports.
IsStaff = IsStaffOrReadOnly
IsOwner = IsOwnerOrReadOnly
