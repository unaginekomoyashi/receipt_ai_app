import os
import base64
import json
import traceback

# Flask Webフレームワークをインポート
import flask

# Google Cloudの各種サービスライブラリをインポート
import vertexai
from vertexai.generative_models import GenerativeModel, Part
from google.cloud import firestore, storage

# このCloud Runサービスが動作するGoogle CloudプロジェクトのIDを環境変数から取得
PROJECT_ID = os.environ.get("GCLOUD_PROJECT", "default-project")

# ----------------------------------
# 各種サービスクライアントの初期化
# ----------------------------------
# Firestoreデータベースに接続
db = firestore.Client(project=PROJECT_ID)
# Cloud Storageに接続
storage_client = storage.Client(project=PROJECT_ID)

# Vertex AIを初期化
# 最新モデルが利用可能なリージョンを指定
LOCATION = "us-central1" 
vertexai.init(project=PROJECT_ID, location=LOCATION)
# 使用するAIモデルを指定
model = GenerativeModel("gemini-2.5-pro")

# Flaskアプリケーションのインスタンスを作成
app = flask.Flask(__name__)

# ----------------------------------
# メインの処理関数
# ----------------------------------
@app.route("/", methods=["POST"])
def analyze_receipt_from_pubsub():
    """
    Pub/Sub経由でCloud Storageのイベント通知を受け取り、
    アップロードされた画像を解析して結果をFirestoreに保存する関数。
    """
    # Pub/Subからのリクエストボディを取得
    envelope = flask.request.get_json()
    if not envelope or "message" not in envelope:
        print("エラー: 不正なPub/Subメッセージ形式です。")
        return ("Bad Request: Invalid Pub/Sub message format", 400)

    pubsub_message = envelope["message"]
    
    # Cloud Storageからのファイル作成イベント（OBJECT_FINALIZE）かを確認
    if "attributes" in pubsub_message and pubsub_message["attributes"]["eventType"] == "OBJECT_FINALIZE":
        bucket_name = pubsub_message["attributes"]["bucketId"]
        file_path = pubsub_message["attributes"]["objectId"]
        
        try:
            # "receipts/{userId}/{...}" 形式のパスかをチェック
            path_parts = file_path.split("/")
            if len(path_parts) < 2 or path_parts[0] != "receipts":
                print(f"ファイルパスの形式が不正なためスキップします: {file_path}")
                return ("Success: Handled.", 204)
            
            user_id = path_parts[1]
            image_id = os.path.splitext(path_parts[2])[0]

            print(f"ユーザーID: {user_id}, 画像ID: {image_id} のレシート解析を開始します。")

            # Cloud Storageから画像をダウンロード
            bucket = storage_client.bucket(bucket_name)
            blob = bucket.blob(file_path)
            
            if not blob.content_type or not blob.content_type.startswith("image/"):
                print(f"画像ファイルではないためスキップします: {file_path}")
                return ("Success: Handled.", 204)
            
            image_bytes = blob.download_as_bytes()
            image_part = Part.from_data(image_bytes, mime_type=blob.content_type)
            
            # AIに渡すプロンプト
            prompt = """
あなたは、画像から複数のレシートを個別に認識し、それぞれを解析できる超高性能な会計専門家AIです。
添付された画像を詳細に分析し、画像に含まれる**すべてのレシート**について、以下の情報を抽出し、**JSON形式のリスト（配列）**で出力してください。
他の説明や前置きは一切不要で、JSONの配列 `[...]` のみを出力してください。

各レシートオブジェクトのフォーマット:
{
  "storeName": "店舗名 (String)",
  "transactionDate": "取引日時 (YYYY-MM-DDTHH:MM:SS形式のString)",
  "subtotalAmount": "割引前の小計金額 (数値, Integer)",
  "totalDiscount": "合計の割引額 (数値, Integer, もし割引がなければ0)",
  "totalAmount": "最終的な支払合計金額 (数値, Integer)",
  "items": [
    { "name": "品目名 (String)", "price": "金額 (数値, Integer)" }
  ]
}

# 非常に重要な指示
- 画像内にレシートが複数枚写っている場合、それぞれを個別のJSONオブジェクトとしてリストに含めてください。
- もしレシートが1枚しか写っていない場合でも、必ず1つの要素を持つリスト `[ {...} ]` の形式で出力してください。
- `items`リストには、値引き、小計、合計、ポイントなどの項目は含めず、純粋な購入品目のみを抽出してください。
- `totalDiscount`には、全ての割引額（クーポン、値引きなど）を合計した数値を計上してください。
- `totalAmount`は、必ず`subtotalAmount`から`totalDiscount`を引いた最終的な支払額と一致させてください。
- 読み取れない項目や存在しない項目は、そのキー自体をJSONに含めないでください。
"""

            # AIを呼び出し
            response = model.generate_content([image_part, prompt])
            cleaned_response = response.text.replace("```json", "").replace("```", "").strip()
            results_list = json.loads(cleaned_response)

            if not isinstance(results_list, list):
                results_list = [results_list]

            # Firestoreにバッチ書き込み
            batch = db.batch()
            for i, receipt_data in enumerate(results_list):
                new_doc_id = f"{image_id}_{i+1}"
                doc_ref = db.collection("receipts").document(user_id).collection("analyzed_data").document(new_doc_id)
                receipt_data["originalImagePath"] = file_path
                receipt_data["analyzedAt"] = firestore.SERVER_TIMESTAMP
                batch.set(doc_ref, receipt_data)
            batch.commit()

            print(f"ユーザーID: {user_id} の画像から、{len(results_list)}枚のレシートデータを正常に保存しました。")
            # 処理が成功した場合、Pub/SubにACK（確認応答）を返すために2xxステータスを返す
            return ("Success: Processed.", 204)

        except Exception as e:
            print(f"画像 {file_path} の処理中にエラーが発生しました: {e}")
            traceback.print_exc()
            # エラーが発生しても、メッセージが再試行ループに陥らないようにACKを返す
            return ("Success: Error handled, not retrying.", 204)

    # OBJECT_FINALIZEイベントでなければ、何もせず終了
    return ("Success: No action taken.", 204)


# ----------------------------------
# Cloud Runでコンテナを起動するためのエントリーポイント
# ----------------------------------
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8080)), debug=True)