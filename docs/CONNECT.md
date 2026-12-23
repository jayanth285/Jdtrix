# Connect your Facebook and Instagram

You do this once. Meta changes its screens from time to time, so labels may differ slightly.

## Before you start

- You manage a Facebook Page.
- For Instagram: the account is a professional account and is linked to that Page.

## 1. Create your Meta app

1. Open [developers.facebook.com/apps](https://developers.facebook.com/apps/) and choose **Create app**.
2. Pick the business type, and add the use cases for managing Pages and for Instagram content.
3. Make sure these permissions are included: `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, `business_management`, `instagram_basic`, `instagram_content_publish`.

## 2. Allow the sign-in to return to Jdtrix

In the app's **Facebook Login** settings, add this to **Valid OAuth Redirect URIs**:

```
https://localhost:8421/oauth/callback
```

## 3. Give Jdtrix the app details

In Jdtrix open **Accounts**. Paste the **App ID** and **App secret** from **App settings → Basic**. If your app uses *Facebook Login for Business*, also paste the ID of the login configuration that contains the permissions above.

Never share the app secret or put it in a file you publish.

## 4. Connect

1. Choose **Connect Facebook and Instagram**.
2. On Facebook, **tick every Page and every Instagram account** you want to use. Meta replaces the earlier choice each time, so anything you leave out loses access.
3. Your browser may warn that `localhost` is not private. That page is Jdtrix on your computer, using a certificate it made itself. Choose **Advanced**, then **Proceed**. If you would rather not, copy the page's full address and paste it into Jdtrix.
4. Back in Jdtrix, choose a brand for each account and press **Test**.

## 5. Go live

1. Switch the Meta app to **Live**. Posts made while it is in development mode can only be seen by people with a role on the app.
2. In Jdtrix choose **Go live**.

## Do I need Meta's App Review?

Meta's [access levels](https://developers.facebook.com/docs/graph-api/overview/access-levels/) page says Standard Access is meant for apps used only by people who have a role on them, which is the case when you use your own app for your own accounts. Letting other people sign in through *your* app needs Advanced Access, with App Review and business verification. That is why each Jdtrix user creates their own app.

## If something goes wrong

| Message | What to do |
|---|---|
| URL blocked, or invalid redirect | The address in step 2 must match exactly |
| Lost access | Connect again and tick every account |
| No Instagram account appears | Make it professional and link it to the Page, then connect again |
| No usable password store (Linux) | Install and unlock GNOME Keyring or KWallet |
