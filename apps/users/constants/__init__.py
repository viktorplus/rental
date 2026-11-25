# Роли — это группы Django (auth.Group), а не поле role у пользователя: права (permissions)
# вешаются на группу, пользователь может быть в обеих группах сразу.
TENANT_GROUP = "tenant"  # арендатор
LANDLORD_GROUP = "landlord"  # арендодатель