# ai_pipeline.py
# End-to-End AI Pipeline
# Intent (BERT) + Priority (Logistic Regression) + Sentiment (VADER)

import re
import joblib
import torch
from transformers import BertTokenizer, BertForSequenceClassification
from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer


# -----------------------------
# LOAD MODELS
# -----------------------------

# Load Intent Detection Model (BERT)
tokenizer = BertTokenizer.from_pretrained("models/intent_model")
intent_model = BertForSequenceClassification.from_pretrained("models/intent_model")
intent_model.eval()

# Intent label mapping (MUST match training)
intent_labels = {
    0: "Billing",
    1: "Technical",
    2: "Account"
}

# Load Priority Classification Model
priority_model = joblib.load("models/priority_model.pkl")
tfidf_vectorizer = joblib.load("models/tfidf_vectorizer.pkl")

# Load Sentiment Analyzer
sentiment_analyzer = SentimentIntensityAnalyzer()


# -----------------------------
# TEXT PREPROCESSING
# -----------------------------

def preprocess_text(text):
    """
    Clean and normalize input text
    """
    text = re.sub(r'[^a-zA-Z0-9\s]', '', text)  # remove special characters
    text = re.sub(r'\s+', ' ', text).strip()   # remove extra spaces
    return text.lower()


# -----------------------------
# INTENT PREDICTION
# -----------------------------

def predict_intent(text):
    inputs = tokenizer(
        text,
        return_tensors="pt",
        truncation=True,
        padding=True
    )

    with torch.no_grad():
        outputs = intent_model(**inputs)

    predicted_class = torch.argmax(outputs.logits, dim=1).item()
    return intent_labels[predicted_class]


# -----------------------------
# PRIORITY PREDICTION
# -----------------------------

def predict_priority(text):
    text_vector = tfidf_vectorizer.transform([text])
    predicted_label = priority_model.predict(text_vector)[0]

    priority_map = {
        0: "Low",
        1: "Medium",
        2: "High"
    }

    return priority_map[predicted_label]


# -----------------------------
# SENTIMENT PREDICTION
# -----------------------------

def predict_sentiment(text):
    score = sentiment_analyzer.polarity_scores(text)["compound"]

    if score >= 0.05:
        return "Positive"
    elif score <= -0.05:
        return "Negative"
    else:
        return "Neutral"


# -----------------------------
# COMBINED PREDICTION PIPELINE
# -----------------------------

def predict_all(user_text):
    clean_text = preprocess_text(user_text)

    intent = predict_intent(clean_text)
    priority = predict_priority(clean_text)
    sentiment = predict_sentiment(clean_text)

    return {
        "intent": intent,
        "priority": priority,
        "sentiment": sentiment
    }


# -----------------------------
# TEST RUN
# -----------------------------

if __name__ == "__main__":
    sample_text = "My payment was deducted twice and I am very angry"
    result = predict_all(sample_text)
    print("Input Text:", sample_text)
    print("Prediction:", result)
