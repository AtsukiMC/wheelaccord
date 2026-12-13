# Wheel Accord

[English](README.md) · [リリース](https://github.com/AtsukiMC/wheelaccord/releases/tag/v0.1.0) · [実例集](examples/pypi/) · [調査方法](study/)

同じバージョンの Python パッケージを複数の OS や Python 版向けにビルドしたとき、wheel ごとに依存関係の宣言が変わっていないかを調べるツールです。

[uv のように複数環境で使うロックファイルを作るツール](https://docs.astral.sh/uv/reference/internals/resolver/#metadata-consistency)は、同じリリースの wheel が共通の依存関係を宣言していると仮定することがあります。たとえば、Linux 向けの wheel から取得した情報を Windows 向けにも使うと、Windows で必要なパッケージがロックファイルから抜ける場合があります。[小さなテスト用パッケージで、欠落と修正の両方を再現できます。](examples/lock-replay/)

[実例をまとめた HTML をダウンロード](https://github.com/AtsukiMC/wheelaccord/releases/download/v0.1.0/wheelaccord-cases.html)して手元で開くと、インストールせずに 6 件の結果を比較できます。OpenMM 8.3.1 では 16 本のうち 8 本だけが `cuda12` と `hip6` を宣言していました。[開発元で修正された](https://github.com/openmm/openmm/pull/5207)後の 8.5.0 は 25 本すべてが一致します。

[PyPI のダウンロード上位 1,000 プロジェクトの調査](study/)では、複数の wheel を比較できた 213 件のうち、メタデータのハッシュが異なるものは 158 件、検査対象の宣言が異なるものは 11 件でした。この 11 件では、試した環境で有効な依存関係に差は見つかりませんでした。[全 213 件のレポート](https://github.com/AtsukiMC/wheelaccord/releases/download/v0.1.0/wheelaccord-study.html)を手元で確認できます。

## 使い方

Python 3.10 以上が必要です。[リリース](https://github.com/AtsukiMC/wheelaccord/releases/tag/v0.1.0)から依存ライブラリを同梱した `wheelaccord.pyz` を取得し、SHA-256 を `SHA256SUMS` と照合します。

```sh
python wheelaccord.pyz pypi openmm==8.5.0
python wheelaccord.pyz pypi openmm==8.3.1 --format html -o openmm.html
python wheelaccord.pyz check dist/
```

最初の例では宣言が一致し、終了コードは `0` です。次の例では差分があるので、HTML を保存したうえで `1` を返します。保存先には既存ファイルと重ならない名前を指定してください。

`check` は、指定したディレクトリの直下にある wheel をオフラインで調べます。対象は同じプロジェクト、同じバージョンの異なるファイル名の wheel 2 本以上です。複数のディレクトリやファイルを指定しても構いません。`pypi` は版を指定し、PyPI で撤回されていない wheel のメタデータを取得します。同じ SHA-256 のファイルは代表 1 件を取得して照合します。どちらのコマンドも、調査対象のパッケージをインストールしたり、実行したりしません。

| 終了コード | 判定 |
| ---: | --- |
| 0 | 依存関係、追加機能、対応 Python 版の宣言が、正規化後にすべて一致しました。 |
| 1 | 宣言に差分があります。どのグループで異なるかを確認してください。 |
| 2 | 入力不足、破損、取得失敗、ハッシュ不一致、保存失敗などで検査を完了できませんでした。 |

`--format` で `text`、`json`、`markdown`、`html` を選べます。既定は標準出力へのテキスト表示です。

## リリース前に検査する

ビルドした wheel を 1 つのディレクトリに集め、公開処理の前に次のステップを追加します。実行環境には Python 3.10 以上と pip が必要です。

```yaml
- uses: AtsukiMC/wheelaccord@v0.1.0
  with:
    path: dist
```

この Action はハッシュを固定した `packaging` を一時ディレクトリに取得します。宣言の不一致や検査エラーがあればステップは失敗します。検査を完了した場合は GitHub Actions の実行概要と JSON に結果を残します。

ビルドする OS ごとに依存関係を書き分けている場合、環境マーカーで条件を表現できるなら、すべての wheel に同じ条件付き依存関係を記載します。具体例は [README の修正例](README.md#what-to-change-when-the-groups-differ)にあります。

検査する項目は `Requires-Dist`、`Provides-Extra`、`Requires-Python` です。論理的に等価でも式の書き方によっては差分になります。レポートに示す環境は説明用の例で、インストールや動作を保証するものではありません。[比較の仕様と制限](docs/comparison.md)も確認してください。
