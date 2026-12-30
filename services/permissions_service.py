from config.permissions import ADMIN_ROLE, PERMISSION_KEYS


class PermissionsService:
    def __init__(self, repository):
        self.repository = repository

    def get_roles(self):
        return self.repository.get_roles()

    def role_exists(self, role_name):
        return self.repository.role_exists(role_name)

    def get_permissions_for_role(self, role_name):
        return self.repository.get_permissions_for_role(role_name)

    def replace_role_permissions(self, role_name, permission_keys):
        role_name = self._get_existing_role(role_name)

        selected_permissions = set(permission_keys)
        unknown_permissions = selected_permissions - PERMISSION_KEYS
        if unknown_permissions:
            raise ValueError("Een of meer geselecteerde rechten zijn onbekend.")
        if "graphs.import" in selected_permissions and "graphs.view" not in selected_permissions:
            raise ValueError("Voor logboekimport is ook het recht om grafieken te bekijken vereist.")

        self.repository.replace_role_permissions(
            role_name,
            sorted(selected_permissions)
        )

    def create_role(self, role_name):
        normalized_name = self._validate_role_name(role_name)
        if self.role_exists(normalized_name):
            raise ValueError("Deze rol bestaat al.")

        self.repository.create_role(normalized_name)
        return normalized_name

    def rename_role(self, role_name, new_role_name):
        role_name = self._get_existing_role(role_name)
        if self._is_protected_role(role_name):
            raise ValueError("De ingebouwde adminrol kan niet worden hernoemd.")

        normalized_name = self._validate_role_name(new_role_name)
        if normalized_name == role_name:
            raise ValueError("Kies een andere naam voor de rol.")
        if (
            normalized_name.lower() != role_name.lower()
            and self.role_exists(normalized_name)
        ):
            raise ValueError("Deze rol bestaat al.")

        self.repository.rename_role(role_name, normalized_name)
        return normalized_name

    def delete_role(self, role_name, replacement_role):
        role_name = self._get_existing_role(role_name)
        if self._is_protected_role(role_name):
            raise ValueError("De ingebouwde adminrol kan niet worden verwijderd.")
        replacement_role = self._get_existing_role(replacement_role)
        if role_name.lower() == replacement_role.lower():
            raise ValueError("Kies een andere rol als vervanging.")

        self.repository.delete_role(role_name, replacement_role)
        return replacement_role

    @staticmethod
    def _validate_role_name(role_name):
        if not isinstance(role_name, str):
            raise ValueError("Vul een rolnaam in.")

        normalized_name = role_name.strip()
        if (
            not normalized_name
            or len(normalized_name) > 20
            or not normalized_name.isprintable()
        ):
            raise ValueError(
                "Een rolnaam moet 1 tot 20 afdrukbare tekens bevatten."
            )

        return normalized_name

    def _get_existing_role(self, role_name):
        if not isinstance(role_name, str):
            raise ValueError("Onbekende rol.")
        normalized_name = role_name.strip()
        for existing_role in self.get_roles():
            if existing_role.lower() == normalized_name.lower():
                return existing_role
        raise ValueError("Onbekende rol.")

    @staticmethod
    def _is_protected_role(role_name):
        return role_name.lower() == ADMIN_ROLE.lower()
