### Security

- **Single sign-on now opens the account it was linked to.** Generic OAuth used the user name or email address even when a link already existed. Administrators who use single sign-on should update.

### Changed

- **An existing account has to be linked before single sign-on can make it an administrator.** This matters only if "Manage admin role" is on and the account is not an administrator yet. Sign in to it with its password and link it from your profile page, or have an administrator give it the role first.
