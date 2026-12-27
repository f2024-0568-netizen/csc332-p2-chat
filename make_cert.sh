#!/bin/sh
# Creates a self-signed certificate for the chat server (valid 90 days).
# server.key stays on the server laptop; server.crt is copied to every client.
openssl req -x509 -newkey rsa:2048 -nodes -keyout server.key -out server.crt \
    -days 90 -subj "/CN=p2-chat-server"
echo "created server.crt and server.key"
