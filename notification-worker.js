self.addEventListener('notificationclick', event => {
  event.notification.close();
  event.waitUntil((async () => {
    const windows = await self.clients.matchAll({type:'window', includeUncontrolled:true});
    const client = windows.find(client => client.url === event.notification.data?.client_url);
    if (client) {
      await client.focus();
      client.postMessage({type:'notification-open', event:event.notification.data});
    }
  })());
});
