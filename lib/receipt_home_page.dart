import 'dart:convert';
import 'dart:typed_data';
import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';
import 'package:http/http.dart' as http;
import 'package:firebase_auth/firebase_auth.dart'; // ログアウト機能のために追加

class ReceiptHomePage extends StatefulWidget {
  const ReceiptHomePage({super.key});
  @override
  State<ReceiptHomePage> createState() => _ReceiptHomePageState();
}

class _ReceiptHomePageState extends State<ReceiptHomePage> {
  Uint8List? _imageBytes;
  String _analysisResult = 'レシートを選択してください';
  bool _isLoading = false;

  final String _cloudFunctionUrl = "https://receipt-940058867637.us-central1.run.app"; 

  Future<void> _pickImage() async {
    final picker = ImagePicker();
    final pickedFile = await picker.pickImage(source: ImageSource.gallery);
    if (pickedFile != null) {
      final bytes = await pickedFile.readAsBytes();
      setState(() {
        _imageBytes = bytes;
        _analysisResult = '「このレシートを解析」ボタンを押してください';
      });
    }
  }

  Future<void> _analyzeReceipt() async {
    if (_imageBytes == null) {
      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('まず画像を選択してください')));
      return;
    }
    setState(() { _isLoading = true; _analysisResult = 'AIがレシートを解析中です...'; });
    try {
      String base64Image = base64Encode(_imageBytes!);
      final response = await http.post(
        Uri.parse(_cloudFunctionUrl),
        headers: {'Content-Type': 'application/json'},
        body: jsonEncode({'image_data': base64Image}),
      );
      if (response.statusCode == 200) {
        var decodedJson = jsonDecode(utf8.decode(response.bodyBytes));
        var prettyJson = const JsonEncoder.withIndent('  ').convert(decodedJson);
        setState(() { _analysisResult = prettyJson; });
      } else {
        setState(() { _analysisResult = 'エラーが発生しました: ${response.body}'; });
      }
    } catch (e) {
      setState(() { _analysisResult = '通信エラー: $e'; });
    } finally {
      setState(() { _isLoading = false; });
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('レシートAI'),
        actions: [ // 右上にログアウトボタンを追加
          IconButton(
            icon: const Icon(Icons.logout),
            onPressed: () async {
              await FirebaseAuth.instance.signOut();
            },
          )
        ],
      ),
      body: Center(
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(16.0),
          child: Column(
            mainAxisAlignment: MainAxisAlignment.center,
            children: <Widget>[
              ElevatedButton.icon(
                icon: const Icon(Icons.image_search),
                label: const Text('レシートを選択'),
                onPressed: _pickImage,
              ),
              const SizedBox(height: 20),
              if (_imageBytes != null)
                Container(
                  padding: const EdgeInsets.all(8.0),
                  decoration: BoxDecoration(border: Border.all(color: Colors.grey), borderRadius: BorderRadius.circular(8.0)),
                  constraints: const BoxConstraints(maxHeight: 400),
                  child: Image.memory(_imageBytes!),
                ),
              const SizedBox(height: 20),
              if (_imageBytes != null && !_isLoading)
                ElevatedButton.icon(
                  icon: const Icon(Icons.analytics_outlined),
                  label: const Text('このレシートを解析'),
                  onPressed: _analyzeReceipt,
                  style: ElevatedButton.styleFrom(backgroundColor: Colors.green, foregroundColor: Colors.white, padding: const EdgeInsets.symmetric(horizontal: 30, vertical: 15), textStyle: const TextStyle(fontSize: 16)),
                ),
              if (_isLoading)
                const Padding(padding: EdgeInsets.all(16.0), child: CircularProgressIndicator()),
              const SizedBox(height: 30),
              const Text('解析結果:', style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold)),
              const SizedBox(height: 10),
              Container(
                padding: const EdgeInsets.all(12.0),
                width: double.infinity,
                decoration: BoxDecoration(color: Colors.black87, borderRadius: BorderRadius.circular(8.0)),
                child: Text(_analysisResult, style: const TextStyle(fontFamily: 'monospace', color: Colors.lightGreenAccent)),
              )
            ],
          ),
        ),
      ),
    );
  }
}