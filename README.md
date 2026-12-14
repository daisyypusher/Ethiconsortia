# Ethiconsortia User Guide

Ethiconsortia is a school-community platform where students, professors, supervisors, and administrators can connect through departments, rooms, sub-rooms, and private conversations.

**Open Ethiconsortia:** https://ethiconsortia.vercel.app

This guide explains how to use the app. Account access and available controls depend on your assigned role and the permissions granted in each room.

**Schools and universities:** [Register your institution](https://ethiconsortia.vercel.app/school-registration.html). After approval, the school contact receives a secure setup link to connect a read-only database (PostgreSQL, MySQL/MariaDB, SQL Server, or Oracle) or a read-only REST/JSON API over HTTPS. API connections support Bearer tokens or custom API-key headers, separate GET/POST student and employee endpoints, configurable identifier request paths, and configurable JSON response paths (including 404 no-match responses) and multiple eligible enrollment statuses. Supabase Edge Function connections send the project API key in `apikey` separately from the function Bearer token in `Authorization`. Database and API credentials are encrypted; a Manager activates each integration after connection tests and identity mapping review. Schools configure separate student and employee identifiers, field labels, and placeholders. Only schools with an approved, undeleted application and an active, verified integration that passes a live health check appear in signup. Health failures temporarily hide a school without revoking its integration or blocking existing users. For Supabase Session Pooler, use the exact host, port 5432, database postgres, a dedicated reader username in role-name.project-ref format, and optionally the provider root CA to verify the TLS certificate.

## Platform management

Platform Managers use the private [Manager Dashboard](https://ethiconsortia.vercel.app/manager). To create the first Leader without server shell access, set `INITIAL_MANAGER_BOOTSTRAP_SECRET` in the Render service Environment to a private random value of at least 32 characters, deploy, then open [Initial Leader setup](https://ethiconsortia.vercel.app/manager-bootstrap). The setup locks after the first Manager is created; remove the environment variable immediately afterward. The Leader can invite additional Managers; invitations expire after 24 hours and each invitee chooses their own username and password. Manager sign-in requires an emailed six-digit verification code. Managers can review school applications, review Database Integration Requests and their preliminary assessments, and view platform audit history. Only the Leader Manager can revoke or reinstate school support, or delete a school application. Revocation removes a school from signup and requires its existing users to change institution in Settings before using the app. Reinstatement requires the approved application, active integration, and a successful live health check. Soft deletion hides it from active views and places it in the Leader-only **Deleted applications** tab, where it can be restored or permanently deleted. Restoring does not reactivate revoked setup links; the Leader can issue a fresh link. Permanent deletion requires typing **DELETE**, removes the application and its database review request and setup credentials, and retains the audit event. An already-created school identity, configured integration, existing student and employee accounts, and their conversations remain intact. Unapproved applications do not create a school directory entry, so their school remains unavailable in the registration dropdown. Backup and other Managers cannot view or manage deleted applications. Only the Leader can manage Manager accounts, appoint a backup Leader, and transfer leadership. In **School applications**, use the status dropdown to filter requests; its options appear as status pills, and the selected status appears as a large Title Case heading above the review panels. The applications list and selected-application details keep independent heights. Open an application to review it, collapse its details when needed, or choose another school or status to close the previous selection. School approval records a decision only and does not automatically connect a school database.

## 1. Create an account and sign in

1. Open Ethiconsortia and select **Create account**.
2. Choose **Student** or **Employee**. You can go back to change this choice.
3. Enter your email and confirm the six-digit verification code in the individual digit boxes. Codes expire after five minutes; request another after the 30-second resend delay.
4. Search for and select your school from the dropdown beneath the school search field, then enter the student or employee identifier shown for that school. Select **Verify** to retrieve the school-recorded name and, for employees, role and department.
5. If the school is marked **Temporarily unavailable**, registration is blocked until its verification service is restored. Existing accounts can still sign in.
6. Choose a unique username and a password with at least eight characters, one uppercase letter, one lowercase letter, one number, and one symbol. Each password requirement is shown as you type. The server verifies the school identity again before creating the account.

Ethiconsortia stores the school reference and verified identifier on the account to prevent the same school identity from registering another account; it does not copy the school's directory.

If you cannot remember your password, use **Forgot password** on the sign-in page and follow the instructions sent to your email.

Keep your password private.

## 2. Find and join rooms

Rooms are the main spaces for school and community conversations.

- Use the room rail on the left to switch between rooms you have joined.
- Select a room to see its sub-rooms.
- To join an existing room, select the **+** button, choose **Join room**, and enter the room's invite code. Invite-code attempts are limited to 20 per 10 minutes; if you reach the limit, wait before trying again.
- To create a room, select **+**, choose **Create a room**, enter its details, and submit. The options available depend on your account and permissions.
- Use **Archived rooms** to view rooms that have been archived and are available to you.

A room host can share the room's invite code with people they want to invite. Keep invite codes within the intended community.

## 3. Navigate sub-rooms

A room can contain separate sub-rooms for different topics.

- Select a sub-room to open its conversation. The selected sub-room name is highlighted.
- A small dot beside a sub-room name means it has unread messages. A red badge beside the name means you have unread mentions there.
- If you have permission to mute sub-rooms, use the bell control beside a sub-room name to mute or unmute it. Muted sub-rooms hide unread and mention badges until you unmute them; opening the sub-room still works normally.
- Announcement sub-rooms cannot be muted.
- Every room includes protected **Student** and **Professor** roles. Verified account types are assigned automatically when a member joins; hosts cannot rename or delete these roles.
- Open **Room Settings → Roles** to search for roles, select a role from the vertical list, edit **Permissions**, rename regular roles, and batch-assign members. Each role entry shows its name and member count. On desktop and tablet, the list stays beside the editor; on phones, role selection and editing use separate screens with a Back control. Batch assignment adds the selected role and keeps each member's other roles. Protected Student and Professor roles cannot be renamed or deleted.
- Select a member to use **Member Permissions** for individual access settings or **Manage Role** to update that member's assigned regular roles. Hosts and administrators configure **Send messages**, **Read message history**, **Manage members**, **Manage Room Settings**, and **Allow muting sub-rooms**. Student and Professor are protected system roles. Individual member permission changes apply to that member even when their assigned roles have different settings. Deny wins when assigned regular roles conflict. Administrators bypass restrictions; Announcements can never be muted.
- Edited messages show an **Edited** label beside their message tag. Open the message's three-dot menu and choose **Edit history** to review changes; messages with no edit history show an explanatory empty state.
- To mention someone, type **@** followed by the beginning of their full name or username. Choose the matching room member from the suggestions; their profile picture and unique username help distinguish people with the same full name.
- Room and sub-room names can include letters, numbers, emoji, and other Unicode characters.
- A room host, department administrator, or member with **Manage Room Settings** can rename every sub-room, including the built-in **General** and **Announcements** channels, using a single name field.
- The built-in **General** and **Announcements** sub-rooms display as plain names without a hashtag, channel symbol, or extra emoji.
- Text sub-rooms are for regular discussion.
- Announcement sub-rooms are intended for important updates.
- Use the room and sub-room navigation controls to browse available spaces.
- A centered timestamp appears before the first message in a sub-room, and whenever a sub-room or direct-message conversation resumes after at least one hour without messages. Today's timestamps show only the time, yesterday's begin with “Yesterday,” and older timestamps include the full date and year. Recent messages in a few readable sub-rooms are preloaded in the background. Reopening a visited or preloaded sub-room displays its cached messages immediately while the app checks for new and edited messages. Preloading does not mark a sub-room as read; unread activity clears only when you actually open it.

Some rooms may have restricted sub-rooms. If you cannot see or participate in one, your assigned role or room permissions may not allow access.

## 4. Send messages and attachments

1. Open the room or private conversation where you want to write.
2. Select the message field at the bottom.
3. Type your message and select **Send**.
4. To attach images or videos, use the attachment button, choose the files, review the attachments, and send your message.
5. Use the emoji button to open the categorized emoji picker. **Frequently Used** appears first and syncs across your signed-in devices as you use emojis.

In room messages, type **@** to open member suggestions. Emojis are inserted at the current cursor, and the picker stays open until you return to the message field or tap outside it.

The attachment, emoji, and send controls sit inside one rounded message field: attachment on the left, emoji on the right, and a send arrow at the far right. The send arrow appears when the message contains non-whitespace text or at least one valid attachment is selected, so files can be sent without a caption. The emoji picker's Flags category displays country, territory, United Nations, pride, and other flags as bundled SVG images. Selecting a flag adds an SVG image preview beside the message field; the flag is included in the sent message without relying on your device's flag font. Sent messages render flags as inline SVG images. The app shows a warning only when a selected attachment exceeds a file-size limit.

You can attach up to five files to a message. Images are limited to 10 MB each, videos to 50 MB each, and combined attachments to 100 MB per message. Upload availability and limits are enforced by the app. To reduce spam, each member can send up to 10 messages in the same conversation within 10 seconds.

### Message actions

Consecutive messages from the same person sent within two minutes are visually grouped. Messages with reactions stay separate from neighboring bubbles.

Depending on the message and your permissions, you may be able to:

- React to a message with an emoji. Both the message reaction picker and message composer emoji picker include search across emoji categories and flag names. On phones and tablets, emojis are arranged in one continuous vertical feed by category, from Frequently Used through Smileys, Animals, Food, Activities, and the remaining categories. Scrolling updates the active category icon; tapping a category jumps to that section. The reaction picker opens in a centered modal, while the message composer picker stays above the composer. On desktop, both remain compact popovers.
- Use different emoji reactions on the same message.
- Select a reaction to see who reacted. You can remove your own reaction from that list; the popup closes and the reaction disappears immediately while the server confirms the change. If removal fails, the app refreshes the server state and restores the reaction if it is still present, so you can try again.
- Swipe an incoming message to the right, or your own message to the left, to reply; desktop users can choose **Reply** from the message menu. Replies show the original message preview; replying to you adds a red unread badge to that conversation.
- Open a message's three-dot menu to edit your own message, copy its text, or forward it to multiple eligible sub-rooms and direct messages. Forwarded messages retain their attachments and identify the original sender; reactions are not copied.
- Forwarding is controlled by the room's **Forward messages** role permission (off by default). You must be a member of each destination room and have both **Send messages** and **Forward messages** access there.
- Use message tags where they are available, such as **Announcement** or **Question**.

On a touch device, press and hold a message to open its quick actions. You can also use the message's action menu.

## 5. Send Direct Messages

Direct Messages let you have a conversation with another member outside the room's public sub-room conversations.

- Open the **Members** panel in the room you share.
- Search for the person by name. Search results are limited to members of the selected room; offline members remain searchable.
- Select a member's name or profile picture to open their profile, then choose **Message**.
- You can also select a member's profile picture in a conversation to open their profile and start a Direct Message.
- Open **Direct Messages** in the room sidebar to continue an existing conversation.

Direct Messages keep their own message history and follow the room's existing membership and access rules.

## 6. View members, presence, and unread activity

- Select **Members** in a conversation to view members of the selected room.
- Use **Search room members** to find a member in that room. Members with Offline status remain in search results. Search fields show a leading magnifying-glass icon, and long placeholders truncate with an ellipsis.
- Profile pictures show a bottom-right presence indicator: green for Online and gray for Offline.
- A small dot beside a room icon means at least one of its sub-rooms has unread messages. Selecting that room turns the dot into the selected-room indicator.
- A red badge on a room icon appears when you have unread mentions or replies in that room. Counts are abbreviated for large totals.
- Reading a sub-room clears its unread dot and its mention/reply badge.
- The flagged-messages control, when available to your account, opens messages that have been flagged for review.

## 7. Manage your profile and account

Open **Settings** beside your profile to manage your account information.

You can:
- Add, change, or remove your profile photo.
- Edit your **About** text.
- View your automatic presence: **Online** while actively using Ethiconsortia and **Offline** when activity stops. Presence can't be set manually.
- Save your profile changes.
- Sign out using the sign-out control.

Your presence is automatic and shared across rooms: **Online** while you're actively using Ethiconsortia and **Offline** when the app is inactive. The app sends an immediate inactive signal when the browser reports that state; a 90-second heartbeat timeout also catches abrupt disconnects. Members can't manually set their presence.

Your registered name is fixed in the profile editor. If your institution is revoked or no longer supported, Ethiconsortia blocks normal app access until you change institution in Settings. Your old room memberships and department-admin assignments are removed; authored messages, files, accounts, and conversation history remain preserved.

### Delete your account

Account deletion is permanent and requires your current password and a confirmation. Read the confirmation carefully before proceeding. Your sign-in access is removed; your registered name, profile photo, messages, private conversations, and uploaded files may remain visible so existing conversation history keeps its context.

## 8. Room hosts and room moderators

Ethiconsortia uses independent room-level permissions. **Manage members** controls membership actions; **Manage Room Settings** controls room details, sub-room structure, and filtered-word settings. A member may have one permission without the other. The room host or a department administrator can grant these permissions.

Depending on the room and granted permissions, room hosts and authorized managers can:

- Review room members.
- Manage member access.
- Configure room details and room structure when they have **Manage Room Settings**.
- Create, rename, and remove sub-rooms.
- Manage filtered words from **Room settings and tools**; filtered words are not displayed directly in the room lobby.
- Open **Room Settings → Roles** to create roles, review each role's member count, and edit role permissions or batch-assign members. Desktop and tablet keep the vertical role list beside the editor; phones use separate role-selection and editing screens. No horizontal scrolling is used in the role editor. Batch assignment adds the selected role without removing other assigned roles. Open a regular role to delete it. Role assignment is managed from this screen; member profiles are used for individual permission settings.
- Every room has protected **Student** and **Professor** roles, assigned automatically according to each member's verified account type. These roles cannot be renamed or deleted.
- Configure all five room permissions inside each role in **Roles**. Regular roles can inherit or override the protected Student or Professor defaults. Member Permissions presents direct access settings without a separate override mode; when a host or authorized manager changes a member's setting, that value becomes a personal exception to the assigned role permissions. Sub-room muting is managed only through roles. Deny wins when assigned roles conflict.
- Members who have permission can use the bell control beside a sub-room to mute or unmute it. Muted sub-rooms hide unread and mention badges. Announcement sub-rooms can never be muted.
- Set which roles can read, send messages, or upload files in a sub-room.
- Archive or restore rooms when authorized.

A room host may need to assign a new host before leaving a room. If a control is unavailable, contact the room host or a department administrator.

## 9. Department administrators

Administrator accounts have additional department-level tools. These tools are available only for departments the administrator is authorized to manage.

Depending on the department, administrators can:

- View and manage department membership.
- Join additional departments using a department ID.
- Remove a member from a department or lift a department ban.
- Ban a member from a department when necessary.
- Manage department rooms and their access.
- Restore archived department rooms.
- Configure room roles and sub-room permissions.

Administrator actions can affect many people. Check the selected department and member before confirming a change.

## 10. Moderation and community guidelines

Ethiconsortia screens messages for content that may violate community rules. Room conversations may receive moderation warnings, and repeated violations can result in a room ban. Administrators may be notified when a ban is issued.

Please:
- Communicate respectfully.
- Keep discussions relevant to the room.
- Do not share harmful, abusive, or inappropriate content.
- Respect room-specific rules and announcement spaces.
- Contact a room host or department administrator if you believe a moderation action was made in error.

## 11. Use Ethiconsortia on different devices

Ethiconsortia is a browser-based app and its layout adapts to different screen sizes.

- On phones, the hamburger opens full-screen room navigation and **Members** opens a full-screen member list. Use the **×** in either header to return to the conversation; opening one view closes the other. Tablets keep their side-panel layout.

- On a computer or tablet, use the room navigation, conversation, and member panels as needed.
- On a phone, use the navigation controls to open rooms, sub-rooms, and member lists.
- For message actions on touch screens, press and hold a message or open its action menu.

For the best experience, use an up-to-date browser and keep your device connected to the internet.

## Flag display

Flags in the emoji picker and chat messages use SVG artwork bundled with the web app. Country, territory, United Nations, pride, and special flags load from the app itself instead of an external image CDN.

## Need help?

For account access, invite codes, department membership, room permissions, or moderation questions, contact your room host or school/department administrator.
