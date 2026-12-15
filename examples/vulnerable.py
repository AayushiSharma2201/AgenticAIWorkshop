import logging
import os
import pickle

import yaml

API_KEY = "sk-live-workshop-demo"

def lookup(user_id):
    query = f"SELECT * FROM users WHERE id = {user_id}"
    return db.execute(query)

def download(name):
    if os.path.exists(name):
        return open(name)
    return open(os.path.join("/var/reports", name))

def load_session(blob):
    return pickle.loads(blob)

def load_config(raw):
    return yaml.load(raw)

def book(slot, taken):
    if slot not in taken:
        taken.add(slot)

def login(password):
    logging.info("password=%s", password)

def ask_model(user_text):
    prompt = f"Answer the user: {user_text}"
    return prompt

@app.route("/admin/export")
def export_all():
    return "all patients"
